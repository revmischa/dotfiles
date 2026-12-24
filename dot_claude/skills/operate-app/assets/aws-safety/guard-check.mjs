// node --test infra/safety/guard-check.mjs   (not named .test so that Vitest leaves it alone)
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { check, parse } from "./guard.mjs";

const TABLE = "aws:dynamodb/table:Table";
const BUCKET = "aws:s3/bucket:Bucket";
const CDN = "aws:cloudfront/distribution:Distribution";
const RULES = "aws:s3/bucketLifecycleConfigurationV2:BucketLifecycleConfigurationV2";
const step = (op, type, name, before, after) => ({ op, type, urn: `urn:pulumi:prod::app::x$${type}::${name}`, old: before && { inputs: before }, new: after && { inputs: after } });
const refused = (steps, config, today) => check(parse(JSON.stringify(steps)), config, today).refused;

test("lets an ordinary release through", () => {
  assert.deepEqual(refused([
    step("update", "aws:lambda/function:Function", "Server", { s3Key: "a" }, { s3Key: "b" }),
    step("replace", "aws:s3/bucketObjectv2:BucketObjectv2", "ServerCode"),
    step("create", TABLE, "NewTable"),
    step("update", CDN, "Cdn", { aliases: ["a.example"], enabled: true }, { aliases: ["a.example", "b.example"], enabled: true }),
    step("update", TABLE, "Table", { deletionProtectionEnabled: false }, { deletionProtectionEnabled: true }),
  ]), []);
  assert.deepEqual(refused([]), []);
});

for (const type of [TABLE, BUCKET, CDN, "aws:dsql/cluster:Cluster", "aws:route53/zone:Zone", "aws:route53/record:Record", "aws:cognito/userPool:UserPool", "aws:backup/plan:Plan"]) {
  for (const op of ["delete", "replace", "create-replacement", "delete-replaced"]) {
    test(`refuses ${op} of ${type}`, () => assert.equal(refused([step(op, type, "Thing")]).length, 1));
  }
}

test("refuses changes that take protection away", () => {
  const cases = [
    [TABLE, { deletionProtectionEnabled: true }, {}],
    [TABLE, { pointInTimeRecovery: { enabled: true } }, { pointInTimeRecovery: { enabled: false } }],
    [BUCKET, { versioning: { enabled: true } }, {}],
    [BUCKET, {}, { forceDestroy: true }],
    ["aws:s3/bucketVersioningV2:BucketVersioningV2", { versioningConfiguration: { status: "Enabled" } }, { versioningConfiguration: { status: "Suspended" } }],
    [CDN, { aliases: ["example.com"] }, { aliases: [] }],
    [CDN, { enabled: true }, { enabled: false }],
  ];
  for (const [type, before, after] of cases) assert.equal(refused([step("update", type, "Thing", before, after)]).length, 1, JSON.stringify([type, before, after]));
});

test("refuses a new or changed rule that deletes files by age", () => {
  assert.equal(refused([step("create", RULES, "Rules", undefined, { rules: [{ expiration: { days: 1 } }] })]).length, 1);
  assert.equal(refused([step("update", RULES, "Rules", { rules: [{ days: 30 }] }, { rules: [{ days: 3 }] })]).length, 1);
  assert.equal(refused([step("update", RULES, "Rules", { rules: [{ days: 30 }], bucket: "a" }, { rules: [{ days: 30 }], bucket: "a", region: "x" })]).length, 0);
});

test("an exception needs the right name, a reason and a date that hasn't passed", () => {
  const steps = [step("delete", TABLE, "Old")];
  const entry = { name: "Old", until: "2027-01-31", why: "empty" };
  assert.equal(refused(steps, { allowed: [entry] }, "2027-01-31").length, 0);
  assert.equal(refused(steps, { allowed: [entry] }, "2027-02-01").length, 1);
  assert.equal(refused(steps, { allowed: [{ ...entry, name: "Other" }] }, "2027-01-01").length, 1);
  assert.equal(refused(steps, { allowed: [{ ...entry, why: "" }] }, "2027-01-01").length, 1);
});

test("a repo can guard more types", () => {
  const steps = [step("delete", "aws:cloudwatch/logGroup:LogGroup", "Logs")];
  assert.equal(refused(steps).length, 0);
  assert.equal(refused(steps, { alsoGuard: { "aws:cloudwatch/logGroup:LogGroup": "kept logs" } }).length, 1);
});

test("reads pulumi preview --json", () => {
  const text = JSON.stringify({ steps: [{ op: "delete", urn: `urn:pulumi:t::p::${TABLE}::AppTable`, oldState: { type: TABLE, inputs: {} } }] });
  assert.equal(check(parse(text)).refused.length, 1);
});

test("refuses what it can't read", () => {
  for (const text of ["", "Error: expired token", '[{"op":"delete"', "{}", '[{"op":"delete","urn":"x"}]']) assert.throws(() => parse(text), undefined, text);
});

test("refuses when the preview command fails, even if it printed a clean list", () => {
  const run = (script) => spawnSync(process.execPath, [fileURLToPath(new URL("guard.mjs", import.meta.url)), "--", process.execPath, "-e", script], { encoding: "utf8" });
  assert.equal(run("console.log('[]')").status, 0);
  assert.equal(run("console.log('[]'); process.exitCode = 1").status, 1);
  assert.equal(run("").status, 1);
});
