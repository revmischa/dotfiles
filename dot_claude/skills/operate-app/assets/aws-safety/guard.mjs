#!/usr/bin/env node
// Reads a deploy preview and refuses it when something that can't be put back would be deleted,
// replaced or left unprotected: anything holding data, a CloudFront distribution, a domain, a user
// pool. Keep this file the same in every app; only guard.json differs.
//
//   node infra/safety/guard.mjs -- npx sst diff --stage production --json
//   node infra/safety/guard.mjs -- pulumi preview --json
//
// It runs the command itself, so a preview that fails or can't be read is refused too.
// Exit code: 0 go ahead, 1 refused.
//
// To remove something on purpose, commit an entry in guard.json. It stops counting after its date:
//   { "name": "OldTable", "until": "2027-01-31", "why": "empty since the move to Postgres" }
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";

const GUARDED = {
  "aws:dynamodb/table:Table": "a table",
  "aws:dynamodb/globalTable:GlobalTable": "a table",
  "aws:s3/bucket:Bucket": "a bucket",
  "aws:s3/bucketV2:BucketV2": "a bucket",
  "aws:dsql/cluster:Cluster": "a database",
  "aws:rds/cluster:Cluster": "a database",
  "aws:rds/instance:Instance": "a database",
  "aws:efs/fileSystem:FileSystem": "a file system",
  "aws:backup/vault:Vault": "a backup vault",
  "aws:kms/key:Key": "an encryption key",
  "aws:secretsmanager/secret:Secret": "a secret",
  "aws:cognito/userPool:UserPool": "a user pool",
  "aws:cloudfront/distribution:Distribution": "a CloudFront distribution",
  "aws:route53/zone:Zone": "a domain's DNS zone",
  "aws:route53/record:Record": "a DNS record",
  "aws:acm/certificate:Certificate": "a certificate",
  "aws:ses/domainIdentity:DomainIdentity": "a sending domain",
  "aws:sesv2/emailIdentity:EmailIdentity": "a sending domain",
  // Not data themselves, but data is lost or exposed without them.
  "aws:s3/bucketVersioning:BucketVersioning": "a bucket's version keeping",
  "aws:s3/bucketVersioningV2:BucketVersioningV2": "a bucket's version keeping",
  "aws:s3/bucketPublicAccessBlock:BucketPublicAccessBlock": "a bucket's public access block",
  "aws:backup/plan:Plan": "a backup plan",
  "aws:backup/selection:Selection": "what a backup plan covers",
};
const LIFECYCLE = /^aws:s3\/bucketLifecycleConfiguration/;

const isOn = (v) => v === true || v === "Enabled" || (Array.isArray(v) ? v.some(isOn) : !!v && typeof v === "object" && isOn(v.enabled ?? v.status));

/** What an update in place would weaken. */
function weakened(type, before = {}, after = {}) {
  const lost = [];
  const turnedOff = (what, get) => isOn(get(before)) && !isOn(get(after)) && lost.push(what);
  turnedOff("delete protection", (x) => x.deletionProtectionEnabled ?? x.deletionProtection);
  turnedOff("point-in-time recovery", (x) => x.pointInTimeRecovery);
  turnedOff("version keeping", (x) => x.versioning ?? x.versioningConfiguration);
  if (after.forceDestroy === true && before.forceDestroy !== true) lost.push("refusing to delete a bucket with files in it");
  if (type === "aws:cloudfront/distribution:Distribution") {
    for (const a of before.aliases ?? []) if (!(after.aliases ?? []).includes(a)) lost.push(`the address ${a}`);
    if (before.enabled === true && after.enabled === false) lost.push("being switched on");
  }
  return lost;
}

/** A preview as [{ op, type, name, before, after }]. */
export function parse(text) {
  const start = text.search(/^\s*[[{]/m);
  if (start < 0) throw new Error("it isn't JSON");
  let data;
  try {
    data = JSON.parse(text.slice(start));
  } catch {
    throw new Error("the JSON isn't complete");
  }
  const steps = Array.isArray(data) ? data : data.steps;
  if (!Array.isArray(steps)) throw new Error("there is no list of steps");
  return steps.map((s) => {
    const before = s.old ?? s.oldState;
    const after = s.new ?? s.newState;
    const type = s.type ?? after?.type ?? before?.type;
    if (!s.op || !s.urn || !type) throw new Error("a step has no operation, name or type");
    return { op: s.op, type, name: s.urn.split("::").at(-1), before: before?.inputs, after: after?.inputs };
  });
}

export function check(steps, { alsoGuard = {}, allowed = [] } = {}, today = new Date().toISOString().slice(0, 10)) {
  const guarded = { ...GUARDED, ...alsoGuard };
  const refused = [];
  const passed = [];
  for (const s of steps) {
    const kind = guarded[s.type];
    const found = [];
    if (kind && (s.op === "delete" || /replac|discard/.test(s.op))) {
      found.push(`${kind} would be ${s.op === "delete" ? "deleted" : "replaced"}`);
    }
    if (kind && s.op === "update") {
      for (const what of weakened(s.type, s.before, s.after)) found.push(`${kind} would lose ${what}`);
    }
    if (LIFECYCLE.test(s.type) && !/^(same|delete|delete-replaced)$/.test(s.op) && JSON.stringify(s.before?.rules) !== JSON.stringify(s.after?.rules ?? null)) {
      found.push("the rule that deletes a bucket's files by age would change");
    }
    for (const why of found) {
      const ok = allowed.find((a) => a.name === s.name && a.why && a.until >= today);
      const line = `${s.name} (${s.type}): ${why}`;
      const list = ok ? passed : refused;
      const entry = ok ? `${line}. Allowed until ${ok.until}: ${ok.why}` : line;
      if (!list.includes(entry)) list.push(entry);
    }
  }
  return { refused, passed };
}

function main() {
  const command = process.argv.slice(process.argv.indexOf("--") + 1);
  if (!process.argv.includes("--") || !command.length) {
    console.error("usage: guard.mjs -- <preview command>");
    process.exit(1);
  }
  const refuse = (message) => {
    console.error(`guard: REFUSED. ${message}`);
    process.exit(1);
  };
  const file = new URL("guard.json", import.meta.url);
  const config = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : {};
  // The preview can hold configuration values, so it is never printed.
  const run = spawnSync(command[0], command.slice(1), { encoding: "utf8", maxBuffer: 1 << 30, stdio: ["ignore", "pipe", "inherit"] });
  if (run.error) refuse(`The preview didn't start: ${run.error.message}`);
  if (run.status !== 0) refuse(`The preview failed (exit code ${run.status}). Run it by itself, without --json, to see why.`);
  let steps;
  try {
    steps = parse(run.stdout);
  } catch (e) {
    refuse(`Couldn't read the preview: ${e.message}.`);
  }
  const { refused, passed } = check(steps, config);
  const counts = {};
  for (const s of steps) counts[s.op] = (counts[s.op] ?? 0) + 1;
  console.log(`guard: ${steps.length} changes ${JSON.stringify(counts)}`);
  for (const line of passed) console.log(`guard: ${line}`);
  if (refused.length) refuse(`\n  ${refused.join("\n  ")}\nIf that is the plan, add it to infra/safety/guard.json with a reason and an end date.`);
  console.log("guard: ok");
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) main();
