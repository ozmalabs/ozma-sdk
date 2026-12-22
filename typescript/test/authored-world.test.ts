// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { AuthoredWorldError, validateAuthoredWorld, AUTHORED_WORLD_REQUIRED } from '../src/authored-world.js';

const good = JSON.parse(readFileSync(new URL('../../conformance/golden/authored-world-v1-positive.json', import.meta.url), 'utf8'));
const negatives = JSON.parse(readFileSync(new URL('../../conformance/golden/authored-world-v1-negative.json', import.meta.url), 'utf8'));

test('accepts shared authored-world positive vector', () => assert.equal(validateAuthoredWorld(good, AUTHORED_WORLD_REQUIRED), good));
for (const vector of negatives) test(`rejects ${vector.case}`, () => assert.throws(() => validateAuthoredWorld(vector.envelope, AUTHORED_WORLD_REQUIRED), AuthoredWorldError));
for (const supported of [[], ['landmarks/v1'], ['landmarks/v1', 'materials/v1']]) {
  test(`requires all authored-world capabilities: ${supported.join(',')}`, () => assert.throws(() => validateAuthoredWorld(good, supported), AuthoredWorldError));
}
for (const [field, count] of [['landmarks', 65], ['materials', 17], ['scenes', 13]] as const) {
  test(`enforces ${field} limit`, () => {
    const value = structuredClone(good);
    const sample = value[field][0] ?? (field === 'materials' ? { metric: 'running', threshold: 1, color: '#abcdef', scale: 1 } : {});
    value[field] = Array(count).fill(sample);
    assert.throws(() => validateAuthoredWorld(value, AUTHORED_WORLD_REQUIRED), AuthoredWorldError);
  });
}
