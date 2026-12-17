// SPDX-License-Identifier: MIT
import test from 'node:test';
import assert from 'node:assert/strict';
import { demo, workshop } from './session.js';

test('two clients retain the original target, reject stale handoff and reconcile one receipt', () => {
  const room = workshop(demo(), true);
  const send = (cmd) => room.act({ turn: room.state().turn, ...cmd });
  const point = () => send({ type: 'point', id: 'sdk:pilot:T2', revision: room.state().revision });
  const original = point();
  const reply = send({ type: 'ask', text: 'What is blocking this?' });
  assert.match(reply.history.at(-1).text, /sdk:pilot:I1/);
  const review = send({ type: 'talk', agent: 'review' });
  const old = {
    type: 'confirm',
    confirm: true,
    id: original.point.id,
    revision: original.revision,
    turn: review.turn,
  };
  assert.throws(() => room.act({ ...old, confirm: false }));
  const next = send({ type: 'advance' });
  assert.deepEqual(next.point, original.point);
  assert.throws(() => room.act(old), /Stale/);
  assert.equal(room.state().receipts.length, 0);
  const fresh = point();
  const submit = { ...old, revision: fresh.revision, turn: fresh.turn };
  const done = room.act(submit);
  assert.equal(done.receipts.length, 1);
  assert.deepEqual(room.act(submit), done);
  assert.throws(() => room.act({ ...submit, type: 'ask', text: 'old draft' }), /changed/);
});

test('authorized projection excludes ambiguous tasks and source failure prevents review', () => {
  const g = demo();
  g.tasks.push(g.tasks[0]);
  g.tasks[1].private = 'not projected';
  const room = workshop(g);
  const s = room.state();
  assert.equal(s.ambiguous, 1);
  assert.equal(s.tasks.length, 2);
  assert.ok(!JSON.stringify(s).includes('not projected'));
  assert.throws(() => room.act({ type: 'advance', turn: s.turn }));
  assert.throws(() =>
    room.act({ type: 'point', turn: s.turn, id: 'sdk:pilot:T2', revision: s.revision }),
  );
  const id = s.tasks[0].id;
  room.act({ type: 'point', turn: s.turn, id, revision: s.revision });
  room.unavailable();
  assert.throws(() =>
    room.act({ type: 'confirm', id, revision: s.revision, confirm: true, turn: room.state().turn }),
  );
  assert.equal(room.state().receipts.length, 0);
});
