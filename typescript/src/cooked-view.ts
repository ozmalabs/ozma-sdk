// SPDX-License-Identifier: MIT
export const COOKED_VIEW_SCHEMA = 'org.ozma.cooked-view/1' as const;
export const COOKED_VIEW_CAPABILITIES = ['flat-mesh/v1', 'perspective/v1'] as const;

export class CookedViewError extends TypeError {}

const exact = (value: unknown, keys: string[], name: string): Record<string, unknown> => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new CookedViewError(`${name} must be an object`);
  const object = value as Record<string, unknown>;
  if (Object.keys(object).length !== keys.length || keys.some(key => !Object.hasOwn(object, key))) {
    throw new CookedViewError(`${name} fields do not match v1`);
  }
  return object;
};
const number = (value: unknown, low: number, high: number): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value >= low && value <= high;

export function validateCookedView(value: unknown, supportedCapabilities: Iterable<string>): unknown {
  const envelope = exact(value, ['schema', 'revision', 'required', 'source', 'mesh', 'camera'], 'envelope');
  if (envelope.schema !== COOKED_VIEW_SCHEMA || envelope.revision !== 1) throw new CookedViewError('unsupported schema or revision');
  const required = envelope.required;
  if (!Array.isArray(required) || required.length !== 2 || new Set(required).size !== 2
    || !COOKED_VIEW_CAPABILITIES.every(capability => required.includes(capability))) {
    throw new CookedViewError('required capability set does not match v1');
  }
  const supported = new Set(supportedCapabilities);
  if (!COOKED_VIEW_CAPABILITIES.every(capability => supported.has(capability))) throw new CookedViewError('required capability unavailable');
  if (typeof envelope.source !== 'string' || !/^[a-z][a-z0-9-]{0,63}$/.test(envelope.source)) throw new CookedViewError('invalid source label');
  const mesh = exact(envelope.mesh, ['sha256', 'triangles'], 'mesh');
  if (typeof mesh.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(mesh.sha256)
    || !Number.isInteger(mesh.triangles) || (mesh.triangles as number) < 1 || (mesh.triangles as number) > 262144) {
    throw new CookedViewError('invalid mesh values');
  }
  const camera = exact(envelope.camera, ['position', 'yaw', 'pitch', 'fov_y_deg', 'width', 'height'], 'camera');
  const position = camera.position;
  if (!Array.isArray(position) || position.length !== 3 || !position.every(item => number(item, -100000, 100000))
    || !number(camera.yaw, -6.284, 6.284) || !number(camera.pitch, -1.56, 1.56)
    || !number(camera.fov_y_deg, 12, 170)
    || !Number.isInteger(camera.width) || (camera.width as number) < 1 || (camera.width as number) > 8192
    || !Number.isInteger(camera.height) || (camera.height as number) < 1 || (camera.height as number) > 8192) {
    throw new CookedViewError('invalid camera values');
  }
  return value;
}
