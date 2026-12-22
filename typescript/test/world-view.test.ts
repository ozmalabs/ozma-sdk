// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { validateWorldView, WORLD_VIEW_CAPABILITIES, WorldViewError } from '../src/world-view.js';

const good = JSON.parse(readFileSync(new URL('../../conformance/golden/world-view-v1-positive.json', import.meta.url), 'utf8'));
const negatives = JSON.parse(readFileSync(new URL('../../conformance/golden/world-view-v1-negative.json', import.meta.url), 'utf8'));

test('accepts shared world-view positive vector', () => assert.equal(validateWorldView(good, WORLD_VIEW_CAPABILITIES), good));
for (const vector of negatives) test(`rejects ${vector.case}`, () => assert.throws(() => validateWorldView(vector.envelope, WORLD_VIEW_CAPABILITIES), WorldViewError));
for (const supported of [['camera/v1'], ['environment/v1'], []]) {
  test(`rejects unsupported capability set ${supported.join(',')}`, () => assert.throws(() => validateWorldView(good, supported), WorldViewError));
}
