// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';

type JsonObject = Record<string, unknown>;
const vector = JSON.parse(readFileSync(new URL('../../conformance/golden/lease-request-binding-v1.json', import.meta.url), 'utf8')) as JsonObject;
const expected = vector.expected as JsonObject;
const expectedRequest = expected.request as JsonObject;
const maximumSafeInteger = Number.MAX_SAFE_INTEGER;
const maximumAmount = 1125899906842624;
const idPattern = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/;
const keys = (value: JsonObject, required: string[], optional: string[] = []) => {
  assert.deepEqual(Object.keys(value).sort(), [...required, ...optional.filter(key => Object.hasOwn(value, key))].sort());
};
const object = (value: unknown, name: string): JsonObject => {
  assert.ok(value !== null && typeof value === 'object' && !Array.isArray(value), `${name} must be an object`);
  return value as JsonObject;
};
const id = (value: unknown, name: string) => {
  assert.equal(typeof value, 'string', `${name} must be a string`);
  assert.match(value as string, idPattern, `${name} must be a bounded identifier`);
};
const integer = (value: unknown, name: string, minimum: number, maximum: number) => {
  // JSON numbers become IEEE-754 numbers in JavaScript. Integer values above
  // Number.MAX_SAFE_INTEGER (9007199254740991) cannot be represented exactly.
  assert.equal(typeof value, 'number', `${name} must be a number`);
  assert.ok(Number.isSafeInteger(value), `${name} must be an exactly representable safe integer`);
  assert.ok((value as number) >= minimum && (value as number) <= maximum, `${name} is out of range`);
};
const validate = (input: unknown): JsonObject => {
  const envelope = object(input, 'request envelope');
  keys(envelope, ['request', 'expectedRevision']);
  integer(envelope.expectedRevision, 'expectedRevision', 1, maximumSafeInteger);
  const request = object(envelope.request, 'request');
  keys(request, ['requestId', 'expectedHostEpoch', 'owner', 'taskClaim', 'workloadDigest', 'resources', 'retainedSharedMemoryBytes', 'ttlMs', 'minimumEnforcement']);
  id(request.requestId, 'requestId');
  integer(request.expectedHostEpoch, 'expectedHostEpoch', 1, maximumSafeInteger);
  const owner = object(request.owner, 'owner');
  keys(owner, ['mesh', 'id']);
  id(owner.mesh, 'owner.mesh');
  id(owner.id, 'owner.id');
  const claim = object(request.taskClaim, 'taskClaim');
  keys(claim, ['source', 'taskId', 'claimEpoch'], ['claimReceipt']);
  id(claim.source, 'taskClaim.source');
  id(claim.taskId, 'taskClaim.taskId');
  integer(claim.claimEpoch, 'claimEpoch', 1, maximumSafeInteger);
  // Absence means no receipt was supplied; a present receipt must be a valid,
  // nonempty identifier. This deliberately does not conflate absent and empty.
  if (Object.hasOwn(claim, 'claimReceipt')) id(claim.claimReceipt, 'taskClaim.claimReceipt');
  assert.equal(typeof request.workloadDigest, 'string');
  assert.match(request.workloadDigest as string, /^[a-f0-9]{64}$/);
  const resources = object(request.resources, 'resources');
  const amountKeys = ['cpuMillis', 'memoryBytes', 'processCount', 'storageBytes'];
  keys(resources, amountKeys);
  for (const name of amountKeys) integer(resources[name], `resources.${name}`, 0, maximumAmount);
  assert.ok(amountKeys.some(name => (resources[name] as number) > 0), 'resources must request a nonzero amount');
  integer(request.retainedSharedMemoryBytes, 'retainedSharedMemoryBytes', 0, maximumAmount);
  integer(request.ttlMs, 'ttlMs', 1, 300000);
  assert.ok(['hard', 'best_effort', 'observe_only'].includes(request.minimumEnforcement as string), 'unsupported minimumEnforcement');
  return envelope;
};

// This test-side writer is intentionally independent of production bindings:
// it serializes the accepted record shape and is compared byte-structure-wise
// (JSON object equality) with the reviewed Rust vector.
const write = (input: unknown): string => JSON.stringify(validate(input));

test('golden Rust lease request is accepted and independently round-trips', () => {
  assert.equal(vector.format, 'org.ozma.lease-request-binding/1');
  assert.equal(vector.schema_pointer, '/$defs/request');
  assert.deepEqual(validate(expected), expected);
  assert.deepEqual(JSON.parse(write(expected)), expected);
});

test('reader rejects renamed, missing, extra, mistyped and unsafe numeric fields', () => {
  const mutations: unknown[] = [];
  const rename = structuredClone(expected) as JsonObject;
  const request = rename.request as JsonObject;
  request.expectedHostEpoch = request.expectedHostEpoch;
  delete request.expectedHostEpoch;
  request.hostEpoch = 4;
  mutations.push(rename);
  const extra = structuredClone(expected) as JsonObject;
  (extra.request as JsonObject).unreviewed = true;
  mutations.push(extra);
  for (const value of [true, '4', 4.5, Number.MAX_SAFE_INTEGER + 1, 0]) {
    const bad = structuredClone(expected) as JsonObject;
    (bad.request as JsonObject).expectedHostEpoch = value;
    mutations.push(bad);
  }
  const unsafeAmount = structuredClone(expected) as JsonObject;
  ((unsafeAmount.request as JsonObject).resources as JsonObject).memoryBytes = maximumAmount + 1;
  mutations.push(unsafeAmount);
  for (const mutation of mutations) assert.throws(() => validate(mutation));
});

test('reader rejects invalid enum, amount, TTL and claim receipt while preserving omission', () => {
  const invalid: unknown[] = [];
  for (const value of ['HARD', '', 'unsupported', 1]) {
    const bad = structuredClone(expected) as JsonObject;
    (bad.request as JsonObject).minimumEnforcement = value;
    invalid.push(bad);
  }
  for (const value of [-1, maximumAmount + 1, false, 1.25]) {
    const bad = structuredClone(expected) as JsonObject;
    ((bad.request as JsonObject).resources as JsonObject).cpuMillis = value;
    invalid.push(bad);
  }
  for (const value of [0, 300001, true, 1.5]) {
    const bad = structuredClone(expected) as JsonObject;
    (bad.request as JsonObject).ttlMs = value;
    invalid.push(bad);
  }
  const emptyReceipt = structuredClone(expected) as JsonObject;
  ((emptyReceipt.request as JsonObject).taskClaim as JsonObject).claimReceipt = '';
  invalid.push(emptyReceipt);
  for (const mutation of invalid) assert.throws(() => validate(mutation));

  const withoutReceipt = structuredClone(expected) as JsonObject;
  const claim = (withoutReceipt.request as JsonObject).taskClaim as JsonObject;
  delete claim.claimReceipt;
  assert.deepEqual(validate(withoutReceipt), withoutReceipt);
  const zeroVector = structuredClone(expected) as JsonObject;
  const resources = (zeroVector.request as JsonObject).resources as JsonObject;
  for (const name of ['cpuMillis', 'memoryBytes', 'processCount', 'storageBytes']) resources[name] = 0;
  assert.throws(() => validate(zeroVector));
  assert.throws(() => validate({...withoutReceipt, unexpected: true}));
});
