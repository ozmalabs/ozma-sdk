// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import test from 'node:test';

// Fixture language: one tag stages an input target; 0xff commits the frame.
// Both widgets paint the same pixel. Hit testing observes only the last commit.
test('private display batches preserve both frame visibility and input target', () => {
  const targets = ['left-button', 'right-button'];
  let staged, visible;
  function receive(tag) {
    if (tag === 255 && staged !== undefined) visible = {pixel: 'white', target: targets[staged]};
    else if (tag < targets.length) staged = tag;
    else throw Error('unbound display tag');
  }
  receive(0); receive(255);
  receive(1);
  assert.deepEqual(visible, {pixel: 'white', target: 'left-button'});
  receive(255);
  assert.deepEqual(visible, {pixel: 'white', target: 'right-button'});
});
