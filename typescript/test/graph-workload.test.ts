import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { validateGraphWorkload, validateGraphWorkloadJson } from "../src/graph-workload.js";
const root = resolve(process.cwd(), "../conformance");
const context = { source: "ozagia", apertureId: "mesh-a/studio", scope: "mesh-a", generation: 7, revision: 12, visibleIds: new Set(["node-a", "node-b"]), supportedCapabilities: new Set(["workload-counts/v1"]) };
describe("graph workload v1", () => {
  it("accepts canonical positive vector", () => assert.equal(validateGraphWorkload(JSON.parse(readFileSync(resolve(root, "golden/graph-workload-v1-positive.json"), "utf8")), context).schema, "ozma.graph-workload/v1"));
  it("rejects every shared negative vector", () => {
    const rows = JSON.parse(readFileSync(resolve(root, "golden/graph-workload-v1-negative.json"), "utf8")) as { case: string; envelope: unknown }[];
    for (const row of rows) assert.throws(() => validateGraphWorkload(row.envelope, context), undefined, row.case);
  });
  it("rejects duplicate JSON keys, bool-like counts and unsafe integers", () => {
    assert.throws(() => validateGraphWorkloadJson('{"schema":"bad","schema":"ozma.graph-workload/v1"}', context));
    const good = JSON.parse(readFileSync(resolve(root, "golden/graph-workload-v1-positive.json"), "utf8"));
    good.records[0].running = true; assert.throws(() => validateGraphWorkload(good, context));
    good.records[0].running = Number.MAX_SAFE_INTEGER + 1; assert.throws(() => validateGraphWorkload(good, context));
  });
});
