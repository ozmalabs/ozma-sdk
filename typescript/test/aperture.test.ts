// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import test from 'node:test';
import {create, fromBinary, toBinary} from '@bufbuild/protobuf';
import {ApertureSchema} from '@ozma/sdk';

test('empty disclosure allowlist is an explicit dimension, never an unconstrained aperture', () => {
  const none = create(ApertureSchema, {values: {disclose: {kind: {case: 'set', value: {values: []}}}}});
  const any = create(ApertureSchema);
  const encoded = toBinary(ApertureSchema, none);
  assert.notDeepEqual(encoded, toBinary(ApertureSchema, any));
  assert.deepEqual(fromBinary(ApertureSchema, encoded), none);
});
