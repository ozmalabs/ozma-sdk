// SPDX-License-Identifier: MIT
import { parseUniqueJson } from "./unique-json.js";

const schema = "org.ozma.span/1";
const purposes = ["inspection", "search", "planning", "selection", "execution", "transport",
  "interaction", "transformation", "verification", "recovery", "compensation", "observation", "replay"] as const;

export type SpanObservation = {
  schema: typeof schema;
  source: string; epoch: string; id: string; occurrence: string; attempt: string;
  graph: { owner: string; id: string; revision: string };
  edge: string;
  direction: "forward" | "reverse";
  purpose: typeof purposes[number];
  phase: "started" | "completed" | "failed";
  basis: "observed" | "inferred" | "declared";
  actor: string; time_ns: string; observed_ns: string;
  predecessors: readonly string[];
  coverage: "complete" | "partial" | "unknown";
} & ({ trace_id: string; span_id: string } | { trace_id?: never; span_id?: never });

function fail(field: string): never { throw new TypeError(`Invalid OzmaSpan ${field}`); }

function fields(value: unknown, required: string[], optional: string[] = []): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value) ||
      required.some(k => !Object.hasOwn(value, k)) ||
      Object.keys(value).some(k => !required.includes(k) && !optional.includes(k))) fail("fields");
  return value as Record<string, unknown>;
}

function identifier(value: unknown): value is string {
  return typeof value === "string" && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(value);
}

function id(value: unknown): string { return identifier(value) ? value : fail("identifier"); }

function ns(value: unknown): string {
  if (typeof value !== "string" || !/^[1-9][0-9]{0,19}$/.test(value) ||
      (value.length === 20 && value > "18446744073709551615")) fail("timestamp");
  return value;
}

function hex(value: unknown, length: number): string {
  if (typeof value !== "string" || value.length !== length || !/^[0-9a-f]+$/.test(value) ||
      /^0+$/.test(value)) fail("trace context");
  return value;
}

function choice<const T extends string>(value: unknown, ...options: T[]): T {
  return options.find(option => option === value) ?? fail("enum");
}

export function spanKey({ source, epoch, id }: SpanObservation): string {
  return `${source}/${epoch}/${id}`;
}

/** Return a detached snapshot in fixed member order, preserving predecessor order. */
export function validateSpan(value: unknown): SpanObservation {
  const e = fields(value, ["schema", "source", "epoch", "id", "occurrence", "attempt", "graph", "edge",
    "direction", "purpose", "phase", "basis", "actor", "time_ns", "observed_ns", "predecessors", "coverage"],
    ["trace_id", "span_id"]);
  if (e.schema !== schema) fail("schema");
  const g = fields(e.graph, ["owner", "id", "revision"]);
  if (!Array.isArray(e.predecessors) || e.predecessors.length > 128) fail("predecessors");
  const predecessors = new Set<string>();
  for (const key of e.predecessors) {
    if (typeof key !== "string" || key.length > 386 || predecessors.has(key)) fail("predecessor");
    const parts = key.split("/");
    if (parts.length !== 3 || !parts.every(identifier)) fail("predecessor");
    predecessors.add(key);
  }
  const trace = Object.hasOwn(e, "trace_id");
  if (trace !== Object.hasOwn(e, "span_id")) fail("trace pair");
  const span: SpanObservation = {
    schema, source: id(e.source), epoch: id(e.epoch), id: id(e.id), occurrence: id(e.occurrence), attempt: id(e.attempt),
    graph: { owner: id(g.owner), id: id(g.id), revision: id(g.revision) }, edge: id(e.edge),
    direction: choice(e.direction, "forward", "reverse"), purpose: choice(e.purpose, ...purposes),
    phase: choice(e.phase, "started", "completed", "failed"), basis: choice(e.basis, "observed", "inferred", "declared"),
    actor: id(e.actor), time_ns: ns(e.time_ns), observed_ns: ns(e.observed_ns), predecessors: [...predecessors],
    coverage: choice(e.coverage, "complete", "partial", "unknown"),
  };
  if (predecessors.has(spanKey(span))) fail("self predecessor");
  return trace ? { ...span, trace_id: hex(e.trace_id, 32), span_id: hex(e.span_id, 16) } : span;
}

export function validateSpanJson(raw: string): SpanObservation {
  return validateSpan(parseUniqueJson(raw));
}

/** Emit one observation without allocating IDs, reading clocks or performing I/O. */
export function emitSpan(span: SpanObservation): string {
  return JSON.stringify(validateSpan(span));
}

/** Check a finite local capture. Missing references remain unresolved. */
export function validateSpanCapture(value: unknown): SpanObservation[] {
  if (!Array.isArray(value)) fail("capture");
  const records = new Map<string, SpanObservation>();
  for (const item of value) {
    const span = validateSpan(item);
    const key = spanKey(span);
    const previous = records.get(key);
    if (previous && JSON.stringify(previous) !== JSON.stringify(span)) fail("conflicting key");
    records.set(key, span);
  }

  // Remove leaves iteratively so long journeys need no recursive stack.
  const successors = new Map<string, number>();
  for (const span of records.values()) {
    for (const key of span.predecessors) {
      if (records.has(key)) successors.set(key, (successors.get(key) ?? 0) + 1);
    }
  }
  const leaves = [...records.keys()].filter(key => !successors.has(key));
  for (const leaf of leaves) {
    for (const key of records.get(leaf)!.predecessors) {
      const count = successors.get(key);
      if (count === undefined) continue;
      successors.set(key, count - 1);
      if (count === 1) leaves.push(key);
    }
  }
  if (leaves.length !== records.size) fail("causal cycle");
  return [...records.values()];
}

export function validateSpanCaptureJson(raw: string): SpanObservation[] {
  return validateSpanCapture(parseUniqueJson(raw));
}
