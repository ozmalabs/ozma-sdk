// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';

// One negotiated byte, with failure tags disjoint from successful outcomes.
function decode(record) {
  if (record.length !== 1) throw Error('invalid length');
  const tag = record[0];
  if (tag === 255) return {fail: 'unknown-pass', payload: null};
  if (tag > 2) throw Error('unknown tag');
  return {return: ['unknown', 'partial', 'complete'][tag]};
}

test('private coverage replies preserve reference outcomes', () => {
  const fixture = JSON.parse(readFileSync(new URL('../../golden/coverage-private-binding.json', import.meta.url)));
  for (const row of fixture.cases) assert.deepEqual(decode(Buffer.from(row.hex, 'hex')), row.expected);
  for (const invalid of [[], [3], [1, 0]]) assert.throws(() => decode(invalid));
});
