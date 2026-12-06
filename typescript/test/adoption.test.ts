// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { Ajv2020 } from 'ajv/dist/2020.js';
import { adoptionPathRevision, assessAdoption as assess, type AdoptionPath, type AdoptionAssessment } from '@ozma/sdk';

const read = (path: string) => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const path: AdoptionPath = read('../../conformance/golden/adoption-switch-path.json');
const target = {mesh: 'home', incarnation: 'switch:A:1', provider: path.provider, operation: path.operation, pathRevision: adoptionPathRevision(path)};
const assessAdoption = (p: AdoptionPath, s: AdoptionAssessment) => assess(p, s, target, 20);
const state: AdoptionAssessment = {
  scope: target, assessedAt: 10, expiresAt: 30, evidenceRefs: ['receipt:42'], grantRef: 'grant:9',
  identified: true, setupAuthorized: true, membership: 'unconfirmed', attempt: 'new',
  satisfied: new Set(path.requirements),
};

test('two same-model switches cannot share an assessment; expiry requires new evidence', () => {
  assert.deepEqual(assess({...path, effects: [...path.effects, 'publish-service']}, state, target, 20), {status: 'waiting', reason: 'evidence'});
  assert.deepEqual(assess(path, state, {...target, incarnation: 'switch:B:1'}, 20), {status: 'waiting', reason: 'evidence'});
  assert.deepEqual(assess(path, state, target, 30), {status: 'waiting', reason: 'evidence'});
});

test('provider declares prerequisites and effects without embedding a credential', () => {
  const validate = new Ajv2020().compile(read('../../spec/schemas/device/adoption-path-v1.schema.json'));
  assert.ok(validate(path));
  assert.ok(!validate({...path, credential: 'inline'}));
  assert.ok(!validate({...path, confirmation: ''}));
});

test('only identified, authorized and equipped paths are ready', () => {
  assert.deepEqual(assessAdoption(path, state), {status: 'ready'});
  assert.deepEqual(assessAdoption(path, {...state, identified: false}), {status: 'waiting', reason: 'identify'});
  assert.deepEqual(assessAdoption(path, {...state, setupAuthorized: false}), {status: 'waiting', reason: 'setup-grant'});
  assert.deepEqual(assessAdoption(path, {...state, satisfied: new Set(['compatible-radio'])}),
    {status: 'waiting', reason: 'requirements', missing: ['network-credential-reference']});
});

test('partial effects and prior ownership do not trigger another commissioning operation', () => {
  for (const attempt of ['uncertain', 'in-progress'] as const) {
    assert.deepEqual(assessAdoption(path, {...state, attempt}), {status: 'reconcile'});
    assert.deepEqual(assessAdoption(path, {...state, attempt, membership: 'confirmed'}), {status: 'confirmed'});
  }
  assert.deepEqual(assessAdoption(path, {...state, membership: 'elsewhere'}), {status: 'waiting', reason: 'transfer'});
});
