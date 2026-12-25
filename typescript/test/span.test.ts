// SPDX-License-Identifier: MIT
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { emitSpan, spanKey, validateSpan, validateSpanJson, validateSpanCapture, validateSpanCaptureJson } from "@ozma/sdk";

const golden = (name: string) => readFileSync(new URL(`../../conformance/golden/span-v1-${name}.json`, import.meta.url), "utf8");
const base = validateSpanJson(golden("positive"));
const traced = validateSpanJson(golden("correlated"));

test("OzmaSpan golden records round-trip without precision loss", () => {
  for (const name of ["positive", "correlated"]) {
    const raw = golden(name);
    assert.deepEqual(JSON.parse(emitSpan(validateSpanJson(raw))), JSON.parse(raw));
  }
  for (const { envelope, case: label } of JSON.parse(golden("negative"))) {
    assert.throws(() => validateSpanJson(JSON.stringify(envelope)), TypeError, label);
    assert.throws(() => emitSpan(envelope), TypeError, label);
  }
});

test("OzmaSpan malformed JSON and escaped duplicate names, including graph members", () => {
  const raw = emitSpan(base);
  for (const text of [raw.slice(1), raw + " null", raw.replace('{', '{"\\u0069d":"other",'),
    raw.replace('"owner":', '"owner":"other","owner":')]) {
    assert.throws(() => validateSpanJson(text), SyntaxError);
    assert.throws(() => validateSpanCaptureJson(`[${text}]`), SyntaxError);
  }
});

test("OzmaSpan closed fields, types, enum values and correlation", () => {
  for (const key of Object.keys(base)) {
    const bad = { ...base };
    Reflect.deleteProperty(bad, key);
    assert.throws(() => validateSpan(bad), TypeError);
  }
  for (const bad of [null, [], true, { ...base, schema: "org.ozma.span/2" },
    { ...base, graph: { ...base.graph, grant: true } }, { ...base, graph: { ...base.graph, revision: 1 } },
    { ...base, span_id: traced.span_id }, { ...traced, trace_id: "0".repeat(32) },
    { ...traced, span_id: "0".repeat(16) }, { ...traced, trace_id: "F".repeat(32) },
    { ...traced, span_id: "a".repeat(15) }, { ...base, predecessors: [null] },
    ...["direction", "purpose", "phase", "basis", "coverage"].map(k => ({ ...base, [k]: "invalid" }))]) {
    assert.throws(() => validateSpan(bad), TypeError);
  }
});

test("OzmaSpan exact identifier, uint64 and fan-in boundaries", () => {
  const max = "a".repeat(128);
  const predecessors = Array.from({ length: 128 }, (_, i) => `${max}/${max}/${String(i).padStart(128, "0")}`);
  const limit = { ...base, actor: max, predecessors, observed_ns: "1", time_ns: "18446744073709551615" };
  assert.deepEqual(validateSpanJson(emitSpan(limit)), limit);
  for (const actor of ["", "_x", "é", "x\n", max + "a", 1]) assert.throws(() => validateSpan({ ...base, actor }));
  for (const time of [0, 1, "0", "01", "-1", "+1", "1\n", "1e2", "١", "18446744073709551616", "1".repeat(21)]) {
    for (const field of ["time_ns", "observed_ns"]) assert.throws(() => validateSpan({ ...base, [field]: time }));
  }
  for (const refs of [[...predecessors, "a/b/c"], [predecessors[0] + "x"], ["a//c"], ["a/b/c/d"], ["a/b/c\n"], new Array(1)]) {
    assert.throws(() => validateSpan({ ...base, predecessors: refs }));
  }
});

test("OzmaSpan retransmissions, distinct visits, unresolved references, conflicts and cycles", () => {
  const next = { ...base, id: "e2", predecessors: [spanKey(base), "outside/b/x"] };
  const reordered = Object.fromEntries(Object.entries(base).reverse());
  assert.deepEqual(validateSpanCapture([next, base, reordered, next]), [next, base]);
  assert.deepEqual(validateSpanCapture([base, traced]), [base, traced]);
  for (const change of [{ attempt: "a2" }, { graph: { ...base.graph, revision: "r2" } },
    { predecessors: [...next.predecessors].reverse() }]) {
    assert.throws(() => validateSpanCapture([next, { ...next, ...change }]), /conflicting key/);
  }
  assert.throws(() => validateSpanCapture([{ ...base, predecessors: [spanKey(next)] }, next]), /cycle/);
  assert.throws(() => validateSpanCaptureJson(emitSpan(base)), TypeError);
});

const capture = process.env.OZMA_SPAN_CAPTURE;
test("OzmaSpan external five-event publishing capture", { skip: !capture }, () => {
  const raw = readFileSync(capture!, "utf8");
  const records = validateSpanCaptureJson(raw);
  assert.deepEqual(records.map(e => e.edge), ["submit", "revise", "submit", "approve", "index_ok"]);
  assert.deepEqual(records.map(e => JSON.parse(emitSpan(e))), JSON.parse(raw));
});
