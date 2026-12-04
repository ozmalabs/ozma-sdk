// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const vector = JSON.parse(readFileSync(new URL('../../golden/signal-routing-draft.json', import.meta.url), 'utf8'));

test('routing policies rank only admissible candidates', () => {
  const rejected = {};
  const eligible = vector.candidates.filter(candidate => {
    const checks = [
      ['required-stream', vector.required_streams.every(stream => candidate.streams.includes(stream))],
      ['grant', candidate.operations.every(operation => vector.granted_operations.includes(operation))],
      ['aperture', candidate.operations.every(operation => vector.enforced_operations.includes(operation))],
    ];
    const firstFailure = checks.find(([, passed]) => !passed);
    if (firstFailure) rejected[candidate.id] = firstFailure[0];
    return firstFailure === undefined;
  });

  const ids = eligible.map(candidate => candidate.id).sort();
  assert.deepEqual(ids, vector.expected.eligible);
  assert.deepEqual(rejected, vector.expected.rejected);
  for (const metric of ['latency_ms', 'disruption']) {
    const bestValue = Math.min(...eligible.map(candidate => candidate[metric]));
    const winner = eligible.filter(candidate => candidate[metric] === bestValue)
      .map(candidate => candidate.id).sort()[0];
    assert.equal(winner, vector.expected[metric]);
  }
});
