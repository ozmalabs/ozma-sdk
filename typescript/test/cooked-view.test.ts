// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { validateCookedView, COOKED_VIEW_CAPABILITIES, CookedViewError } from '../src/cooked-view.js';

const positives = JSON.parse(readFileSync(new URL('../../conformance/golden/cooked-view-v1-positive.json', import.meta.url), 'utf8'));
const negatives = JSON.parse(readFileSync(new URL('../../conformance/golden/cooked-view-v1-negative.json', import.meta.url), 'utf8'));

for (const manifest of positives) test('accepts shared cooked-view positive vector', () => assert.equal(validateCookedView(manifest, COOKED_VIEW_CAPABILITIES), manifest));
for (const vector of negatives) test(`rejects ${vector.case}`, () => assert.throws(() => validateCookedView(vector.envelope, COOKED_VIEW_CAPABILITIES), CookedViewError));
for (const supported of [[], ['flat-mesh/v1'], ['perspective/v1']]) {
  test(`rejects unsupported capability set ${supported.join(',')}`, () => assert.throws(() => validateCookedView(positives[0], supported), CookedViewError));
}
