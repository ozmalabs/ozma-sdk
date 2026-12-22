// SPDX-License-Identifier: MIT
import { parseUniqueJson } from "./unique-json.js";

export type GraphWorkloadContext = {
  source: string; apertureId: string; scope: string; generation: number; revision: number;
  visibleIds: ReadonlySet<string>; supportedCapabilities: ReadonlySet<string>;
};
export type GraphWorkloadRecord = { id: string; running: number; queued: number; attempts: number };
export type GraphWorkload = { schema: "ozma.graph-workload/v1"; source: string; apertureId: string; scope: string; generation: number; revision: number; required: ["workload-counts/v1"]; records: GraphWorkloadRecord[] };
const integer = (v: unknown): v is number => typeof v === "number" && Number.isSafeInteger(v) && v >= 0;
const keys = (v: object, expected: string[]) => Object.keys(v).length === expected.length && expected.every(k => Object.hasOwn(v, k));
function fail(message: string): never { throw new TypeError(message); }

export function validateGraphWorkload(value: unknown, context: GraphWorkloadContext): GraphWorkload {
  if (!value || typeof value !== "object" || Array.isArray(value) || !keys(value, ["schema", "source", "apertureId", "scope", "generation", "revision", "required", "records"])) fail("invalid graph workload fields");
  const e = value as Record<string, unknown>;
  if (e.schema !== "ozma.graph-workload/v1") fail("unsupported schema");
  for (const k of ["source", "apertureId", "scope"] as const) if (typeof e[k] !== "string" || !e[k]) fail(`invalid ${k}`);
  if (!integer(e.generation) || !integer(e.revision)) fail("invalid version");
  if (e.source !== context.source || e.apertureId !== context.apertureId || e.scope !== context.scope || e.generation !== context.generation || e.revision !== context.revision) fail("identity or version mismatch");
  if (!Array.isArray(e.required) || e.required.length !== 1 || e.required[0] !== "workload-counts/v1" || !context.supportedCapabilities.has("workload-counts/v1")) fail("unsupported required capability");
  if (!Array.isArray(e.records) || e.records.length > 4096) fail("invalid records");
  const seen = new Set<string>();
  for (const r of e.records) {
    if (!r || typeof r !== "object" || Array.isArray(r) || !keys(r, ["id", "running", "queued", "attempts"])) fail("invalid record fields");
    const row = r as Record<string, unknown>;
    if (typeof row.id !== "string" || !/^[A-Za-z][A-Za-z0-9_:-]{0,63}$/.test(row.id)) fail("invalid record id");
    if (seen.has(row.id)) fail("duplicate record id"); seen.add(row.id);
    if (!context.visibleIds.has(row.id)) fail("record id is not visible");
    if (![row.running, row.queued, row.attempts].every(integer)) fail("invalid counts");
    if ((row.running as number) + (row.queued as number) > (row.attempts as number)) fail("count law violated");
  }
  return value as GraphWorkload;
}
export function validateGraphWorkloadJson(raw: string, context: GraphWorkloadContext): GraphWorkload {
  return validateGraphWorkload(parseUniqueJson(raw), context);
}
