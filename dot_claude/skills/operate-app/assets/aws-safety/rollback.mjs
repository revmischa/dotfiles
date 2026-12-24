#!/usr/bin/env node
// Puts an earlier release of the site's server back, in under a minute, without a build.
//
//   node infra/safety/rollback.mjs list
//   node infra/safety/rollback.mjs to previous
//   node infra/safety/rollback.mjs to 41
//   node infra/safety/rollback.mjs to 41 --keep-env     code only; settings stay as they are now
//
// Every deploy publishes a numbered copy of the server: its code, settings and environment as they
// ran. This copies one back over the running function and clears CloudFront's cache. The files old
// pages ask for (/_next/static) are still in the bucket, because deploys never delete them.
//
// It does not touch the database, the crons and workers, CloudFront's own code, or files in public/
// that kept their name. And the next deploy ships main again: revert the bad commit first.
//
// The deploy tool doesn't know the settings were changed here, and leaves alone what it believes is
// already right. RELEASE_SHA in the server's environment, new with every release, makes it write them.
//
// Keep this file the same in every app; only rollback.json differs. It uses the AWS CLI
// and whatever AWS_PROFILE says, and never prints a setting's value.
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";

const { region, functionPrefix, distributionId, codeBucket, url } = JSON.parse(readFileSync(process.env.ROLLBACK_CONFIG ?? new URL("rollback.json", import.meta.url), "utf8"));
const started = Date.now();
const say = (text) => console.log(`${((Date.now() - started) / 1000).toFixed(1).padStart(6)}s  ${text}`);
const run = promisify(execFile);
const aws = async (...args) => {
  const { stdout } = await run("aws", [...args, "--region", region, "--output", "json"], { maxBuffer: 1 << 28, env: { ...process.env, AWS_PAGER: "" } });
  return stdout.trim() ? JSON.parse(stdout) : {};
};

const [action, target, flag] = process.argv.slice(2);
if (!(action === "list" || (action === "to" && /^(previous|\d+)$/.test(target ?? ""))) || (flag && flag !== "--keep-env")) {
  console.error("usage: rollback.mjs list | to previous [--keep-env] | to <version> [--keep-env]");
  process.exit(2);
}

const { Functions } = await aws("lambda", "list-functions");
const names = Functions.map((f) => f.FunctionName).filter((n) => n.startsWith(functionPrefix));
if (names.length !== 1) throw new Error(`expected one function named ${functionPrefix}*, found ${names.length}`);
const name = names[0];
const all = (await aws("lambda", "list-versions-by-function", "--function-name", name)).Versions;
const live = all.find((v) => v.Version === "$LATEST");
const versions = all.filter((v) => v !== live).sort((a, b) => b.Version - a.Version);
const vars = (v) => v.Environment?.Variables ?? {};
const settings = (v) => ({ Handler: v.Handler, Runtime: v.Runtime, MemorySize: v.MemorySize, Timeout: v.Timeout });
const same = (a, b) => a.CodeSha256 === b.CodeSha256;
const changedVars = (a, b) => [...new Set([...Object.keys(vars(a)), ...Object.keys(vars(b))])].filter((k) => vars(a)[k] !== vars(b)[k]).sort();
const settingsDiffer = (a, b) => JSON.stringify(settings(a)) !== JSON.stringify(settings(b));
const current = versions.find((v) => same(v, live) && !changedVars(v, live).length && !settingsDiffer(v, live)) ?? versions.find((v) => same(v, live));
// The newest one that would change something: other code, or the same code with other settings. The
// commit in RELEASE_SHA alone doesn't count: that is the same release sent out twice.
const previous = versions.find((v) => (!current || +v.Version < +current.Version) && (!same(v, live) || settingsDiffer(v, live) || changedVars(v, live).some((k) => k !== "RELEASE_SHA")));

if (action === "list") {
  for (const v of versions.slice(0, 15)) {
    console.log(`${v.Version.padStart(5)}  ${v.LastModified.slice(0, 19)}Z  ${(vars(v).RELEASE_SHA ?? "").slice(0, 8).padEnd(8)}  ${(v.CodeSize / 1e6).toFixed(0)} MB${v === current ? "  <- running" : v === previous ? "  <- previous" : ""}`);
  }
  if (!current) console.log("The running code has no numbered copy.");
  process.exit(0);
}

const wanted = target === "previous" ? previous : versions.find((v) => v.Version === target);
if (!wanted) throw new Error(`no version ${target} of ${name}`);
say(`${name}: ${current ? `version ${current.Version}` : "unnumbered code"} -> version ${wanted.Version} (${wanted.LastModified.slice(0, 19)}Z)`);

const dir = mkdtempSync(join(tmpdir(), "rollback-"));
const key = `rollback/${process.pid}-${Date.now()}.zip`;
const settled = () => aws("lambda", "wait", "function-updated-v2", "--function-name", name);
let uploaded = false;
try {
  if (!same(wanted, live)) {
    const { Code } = await aws("lambda", "get-function", "--function-name", name, "--qualifier", wanted.Version);
    const zip = Buffer.from(await (await fetch(Code.Location)).arrayBuffer());
    if (createHash("sha256").update(zip).digest("base64") !== wanted.CodeSha256) throw new Error("the downloaded code doesn't match its checksum");
    const file = join(dir, "code.zip");
    writeFileSync(file, zip);
    // Through S3 because a direct upload stops at 50 MB.
    await aws("s3api", "put-object", "--bucket", codeBucket, "--key", key, "--body", file);
    uploaded = true;
    say(`fetched ${(zip.length / 1e6).toFixed(0)} MB`);
    await aws("lambda", "update-function-code", "--function-name", name, "--s3-bucket", codeBucket, "--s3-key", key);
    await settled();
    say("old code running");
  }
  const names = changedVars(wanted, live);
  const resized = settingsDiffer(wanted, live);
  if (names.length || resized) {
    say(`settings that differ: ${[...names, ...(resized ? ["memory, timeout or runtime"] : [])].join(", ")}`);
    if (flag === "--keep-env") say("left as they are");
    else {
      const file = join(dir, "config.json");
      writeFileSync(file, JSON.stringify({ FunctionName: name, ...settings(wanted), Environment: { Variables: vars(wanted) } }), { mode: 0o600 });
      await aws("lambda", "update-function-configuration", "--cli-input-json", `file://${file}`);
      await settled();
      say(`old settings back. If one of those is a secret replaced since then: \`to ${current?.Version ?? "<newest>"}\`, then this again with --keep-env`);
    }
  }
} finally {
  rmSync(dir, { recursive: true, force: true });
  if (uploaded) await aws("s3api", "delete-object", "--bucket", codeBucket, "--key", key);
}

const { Invalidation } = await aws("cloudfront", "create-invalidation", "--distribution-id", distributionId, "--paths", "/*");
const page = await fetch(url, { headers: { "user-agent": "rollback-check" }, redirect: "manual" });
say(`${url} answers ${page.status}; CloudFront is clearing its cache`);
await aws("cloudfront", "wait", "invalidation-completed", "--distribution-id", distributionId, "--id", Invalidation.Id);
say("cache cleared. Now revert the bad commit: the next deploy ships main again.");
if (page.status >= 400) process.exit(1);
