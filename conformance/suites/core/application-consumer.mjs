// SPDX-License-Identifier: MIT
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';

const { application, hints, trace } = JSON.parse(readFileSync(
  new URL('../../golden/application-interaction.json', import.meta.url), 'utf8'));

test('DOM local events round-trip independently of the visual presentation', () => {
  const target = new EventTarget();
  const seen = [];
  target.addEventListener('ozma:interaction', ({ detail }) => {
    assert.equal(detail.app_id, application.app_id);
    assert.equal(detail.revision, application.revision);
    seen.push(structuredClone(detail));
  });
  for (const record of trace) {
    target.dispatchEvent(new CustomEvent('ozma:interaction', { detail: structuredClone(record) }));
  }
  assert.deepEqual(seen, trace);
  const button = hints.bindings.find(b => b.surface === 'web');
  assert.equal(button.task, seen[5].task);
  assert.equal(application.tasks[button.task].confirmation, true);
});
