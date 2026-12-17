// SPDX-License-Identifier: MIT
// Independent Node reader for the shared Interface Intent trace. This checks
// declared fixture invariants only; it is not a renderer or provider test.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const fixture = JSON.parse(readFileSync(new URL('../../golden/interface-intent-i0.json', import.meta.url), 'utf8'));

function step(event) {
  const row = fixture.trace.find((candidate) => candidate.event === event);
  assert.ok(row, `missing trace event ${event}`);
  return row;
}

test('JavaScript independently reads the shared cross-mesh trace', () => {
  assert.deepEqual(fixture.identity.nodes.map(({ instance }) => [instance.host.scope, instance.instance_id]), [
    ['mesh-a', 'instance-a'], ['mesh-b', 'instance-b'],
  ]);
  const selected = step('select-b');
  assert.equal(selected.state_after.selected, 'studio-b');
  assert.equal(selected.state_after.active, 'studio-a');
  assert.equal(selected.effect_count, 0);
  const draft = step('edit-draft');
  assert.equal(draft.state_after.draft, 'pending-b');
  assert.equal(draft.effect_count, 0);
  const disabled = step('disable-before-confirm');
  assert.equal(disabled.rule_outcomes['activation-guard'], 'violated');
  assert.equal(disabled.effect_count, 0);
  const lostReply = step('confirm-fresh-lose-reply');
  const reconciled = step('reconcile-owner');
  assert.equal(lostReply.effect_count, 1);
  assert.equal(reconciled.effect_count, 1);
  assert.equal(reconciled.owner_receipt.status, 'committed');
  assert.equal(reconciled.interaction, 'read-owner-state-not-retry');
  const revoked = step('remount-reuse-row-id-revoke');
  assert.equal(revoked.state_after.disclosure, 'revoked');
  assert.equal(revoked.state_after.draft, null);
  assert.equal(revoked.effect_count, 1);
});
