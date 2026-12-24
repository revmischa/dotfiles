// node --test infra/safety/rollback-check.mjs   (a stand-in for the AWS CLI, no account needed)
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

/** Which version `to previous` would take, as `list` marks it. Versions are oldest first; the last one is live. */
function previous(versions) {
  const dir = mkdtempSync(join(tmpdir(), "rollback-check-"));
  try {
    const all = versions.map(({ code, memory = 1024, ...vars }, i) => ({
      Version: `${i + 1}`, LastModified: "2030-01-01T00:00:00.000+0000", CodeSize: 1e6, CodeSha256: code, MemorySize: memory, Environment: { Variables: vars },
    }));
    const answers = { "list-functions": { Functions: [{ FunctionName: "app-Server-x" }] }, "list-versions-by-function": { Versions: [{ ...all.at(-1), Version: "$LATEST" }, ...all] } };
    writeFileSync(join(dir, "aws"), `#!${process.execPath}\nconsole.log(JSON.stringify(${JSON.stringify(answers)}[process.argv[3]]));\n`);
    chmodSync(join(dir, "aws"), 0o755);
    writeFileSync(join(dir, "rollback.json"), JSON.stringify({ region: "us-east-1", functionPrefix: "app-Server" }));
    const run = spawnSync(process.execPath, [fileURLToPath(new URL("rollback.mjs", import.meta.url)), "list"], {
      encoding: "utf8", env: { ...process.env, PATH: `${dir}:${process.env.PATH}`, ROLLBACK_CONFIG: join(dir, "rollback.json") },
    });
    assert.equal(run.status, 0, run.stderr);
    return run.stdout.split("\n").find((l) => l.includes("<- previous"))?.trim().split(/\s+/)[0];
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test("goes back to the release before", () => assert.equal(previous([{ code: "a" }, { code: "b" }, { code: "c" }]), "2"));
test("a release that only changed a setting counts", () => assert.equal(previous([{ code: "a" }, { code: "b", MODE: "good" }, { code: "b", MODE: "bad" }]), "2"));
test("so does one that only changed the memory", () => assert.equal(previous([{ code: "a" }, { code: "b" }, { code: "b", memory: 128 }]), "2"));
test("skips the same release sent out twice", () => assert.equal(previous([{ code: "a", RELEASE_SHA: "1" }, { code: "b", RELEASE_SHA: "2" }, { code: "b", RELEASE_SHA: "3" }]), "1"));
test("the first release has nothing to go back to", () => assert.equal(previous([{ code: "a" }]), undefined));
