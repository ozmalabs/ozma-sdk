// SPDX-License-Identifier: MIT
import { validateWorldView } from './world-view.js';

export const AUTHORED_WORLD_SCHEMA = 'org.ozma.authored-world/1' as const;
export const AUTHORED_WORLD_REQUIRED = ['landmarks/v1', 'materials/v1', 'scenes/v1'] as const;
export class AuthoredWorldError extends TypeError {}

const exact = (value: unknown, keys: string[], label: string): Record<string, unknown> => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new AuthoredWorldError(`${label} must be an object`);
  const record = value as Record<string, unknown>;
  if (Object.keys(record).length !== keys.length || keys.some(key => !Object.hasOwn(record, key))) throw new AuthoredWorldError(`${label} fields do not match v1`);
  return record;
};
const named = (items: unknown, max: number, label: string): Record<string, unknown>[] => {
  if (!Array.isArray(items) || items.length > max) throw new AuthoredWorldError(`invalid ${label} list`);
  const names = items.map(item => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) throw new AuthoredWorldError(`invalid ${label}`);
    const name = (item as Record<string, unknown>).name;
    if (typeof name !== 'string' || !name.trim() || name.length > 80) throw new AuthoredWorldError(`invalid ${label} name`);
    return name;
  });
  if (new Set(names).size !== names.length) throw new AuthoredWorldError(`duplicate ${label} name`);
  return items as Record<string, unknown>[];
};
const finite = (v: unknown, low: number, high: number): v is number => typeof v === 'number' && Number.isFinite(v) && v >= low && v <= high;

export function validateAuthoredWorld(value: unknown, supportedCapabilities: Iterable<string>): unknown {
  const envelope = exact(value, ['schema', 'revision', 'required', 'landmarks', 'materials', 'scenes'], 'envelope');
  if (envelope.schema !== AUTHORED_WORLD_SCHEMA || envelope.revision !== 1 || !Array.isArray(envelope.required)
    || envelope.required.length !== 3 || envelope.required.some((v, i) => v !== AUTHORED_WORLD_REQUIRED[i])) throw new AuthoredWorldError('unsupported schema, revision, or required set');
  const supported = new Set(supportedCapabilities);
  if (!AUTHORED_WORLD_REQUIRED.every(capability => supported.has(capability))) throw new AuthoredWorldError('required capability unavailable');
  for (const item of named(envelope.landmarks, 64, 'landmark')) {
    exact(item, ['name', 'region', 'id', 'binding', 'x', 'y', 'z'], 'landmark');
    if (typeof item.region !== 'string' || item.region.length > 80 || ![item.id, item.binding].every(v => typeof v === 'string' && v.length > 0 && v.length <= 4096)
      || !['x', 'y', 'z'].every(k => finite(item[k], -1, 1))) throw new AuthoredWorldError('invalid landmark');
  }
  if (!Array.isArray(envelope.materials) || envelope.materials.length > 16) throw new AuthoredWorldError('invalid materials list');
  for (const raw of envelope.materials) {
    const item = exact(raw, ['metric', 'threshold', 'color', 'scale'], 'material');
    if (!['running', 'queued', 'attempts'].includes(item.metric as string) || typeof item.threshold !== 'number' || !Number.isInteger(item.threshold) || item.threshold < 1 || item.threshold > 1_000_000
      || typeof item.color !== 'string' || !/^#[\da-f]{6}$/i.test(item.color) || !finite(item.scale, .5, 2)) throw new AuthoredWorldError('invalid material');
  }
  for (const raw of named(envelope.scenes, 12, 'scene')) {
    const item = exact(raw, ['name', 'view', 'layout', 'comparison', 'depth'], 'scene');
    const layouts = ['orbit', 'layers', 'matrix', 'spatial', 'dependencies'];
    if (typeof item.depth !== 'boolean' || !layouts.includes(item.layout as string) || (item.comparison !== null && !layouts.includes(item.comparison as string))) throw new AuthoredWorldError('invalid scene');
    validateWorldView(item.view, ['camera/v1', 'environment/v1']);
  }
  return value;
}
