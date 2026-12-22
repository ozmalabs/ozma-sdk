// SPDX-License-Identifier: MIT
export const WORLD_VIEW_SCHEMA = 'org.ozma.world-view/1' as const;
export const WORLD_VIEW_CAPABILITIES = ['camera/v1', 'environment/v1'] as const;

export class WorldViewError extends TypeError {}

const exact = (value: unknown, keys: string[], name: string): Record<string, unknown> => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new WorldViewError(`${name} must be an object`);
  const object = value as Record<string, unknown>;
  if (Object.keys(object).length !== keys.length || keys.some(key => !Object.hasOwn(object, key))) {
    throw new WorldViewError(`${name} fields do not match v1`);
  }
  return object;
};
const number = (value: unknown, low: number, high: number): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value >= low && value <= high;

export function validateWorldView(value: unknown, supportedCapabilities: Iterable<string>): unknown {
  const envelope = exact(value, ['schema', 'revision', 'required', 'camera', 'environment'], 'envelope');
  if (envelope.schema !== WORLD_VIEW_SCHEMA || envelope.revision !== 1) throw new WorldViewError('unsupported schema or revision');
  const required = envelope.required;
  if (!Array.isArray(required) || required.length !== 2 || new Set(required).size !== 2
    || !WORLD_VIEW_CAPABILITIES.every(capability => required.includes(capability))) {
    throw new WorldViewError('required capability set does not match v1');
  }
  const supported = new Set(supportedCapabilities);
  if (!WORLD_VIEW_CAPABILITIES.every(capability => supported.has(capability))) throw new WorldViewError('required capability unavailable');
  const camera = exact(envelope.camera, ['zoom', 'panX', 'panY', 'yaw', 'pitch'], 'camera');
  if (!number(camera.zoom, 1, 100) || !number(camera.panX, -100, 100) || !number(camera.panY, -100, 100)
    || !number(camera.yaw, -2 * Math.PI, 2 * Math.PI) || !number(camera.pitch, -1.56, 1.56)) {
    throw new WorldViewError('invalid camera values');
  }
  const environment = exact(envelope.environment, ['background', 'light', 'haze'], 'environment');
  if (typeof environment.background !== 'string' || !/^#[\da-f]{6}$/i.test(environment.background)
    || !number(environment.light, 0.2, 2) || !number(environment.haze, 0, 1)) {
    throw new WorldViewError('invalid environment values');
  }
  return value;
}
