// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { Ajv2020 } from 'ajv/dist/2020.js';
import { adoptionPathRevision, assessAdoption as assess, type AdoptionPath, type AdoptionAssessment } from '@ozma/sdk';
import { detectAdoptionPaths, type DetectionProfile } from '@ozma/sdk';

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

test('LIFX uses the same adoption contract for Matter and legacy AP setup', () => {
  const validate = new Ajv2020().compile(read('../../spec/schemas/device/adoption-path-v1.schema.json'));
  for (const [name, missing] of [
    ['lifx-matter-wifi', 'setup-code-reference'],
    ['lifx-legacy-softap', 'authenticated-setup-peer'],
  ]) {
    const path: AdoptionPath = read(`../../examples/adoption/${name}.json`);
    assert.ok(validate(path), JSON.stringify(validate.errors));
    assert.ok(path.requirements.includes(missing));
    const scope = {mesh: 'home', incarnation: 'lifx:unit-1', provider: path.provider,
      operation: path.operation, pathRevision: adoptionPathRevision(path)};
    const assessment = {...state, scope, satisfied: new Set(path.requirements)};
    assert.deepEqual(assess(path, assessment, scope, 20), {status: 'ready'});
    assert.deepEqual(assess(path, {...assessment, satisfied: new Set(path.requirements.filter(ref => ref !== missing))}, scope, 20),
      {status: 'waiting', reason: 'requirements', missing: [missing]});
    const dispatched: AdoptionAssessment = {...assessment, attempt: 'uncertain'};
    assert.deepEqual(assess(path, dispatched, scope, 20), {status: 'reconcile'});
    assert.deepEqual(assess(path, {...dispatched, membership: 'confirmed'}, scope, 20), {status: 'confirmed'});
  }
});

test('fresh LIFX observations suggest paths without identifying or admitting a device', () => {
  const profile: DetectionProfile = read('../../examples/adoption/lifx-detection.json');
  const validate = new Ajv2020().compile(read('../../spec/schemas/device/detection-profile-v1.schema.json'));
  assert.ok(validate(profile), JSON.stringify(validate.errors));
  assert.ok(!validate({...profile, rules: [{...profile.rules[0], match: {}}]}));
  const metadata = {observer: 'radio-1', scope: 'home', sourceRef: 'scan-1', observedAt: 10, expiresAt: 30};
  const wifi = {...metadata, signal: 'wifi-access-point', attributes: {ssid: 'LIFX A19 D073D5'}};
  const matter = {...metadata, signal: 'matter-commissionable', attributes: {'vendor-id': '0x1423'}};
  const expected = (file: string) => {
    const {provider, operation}: AdoptionPath = read(`../../examples/adoption/${file}.json`);
    return [{provider, operation}];
  };
  assert.deepEqual(detectAdoptionPaths(profile, wifi, 20), expected('lifx-legacy-softap'));
  assert.deepEqual(detectAdoptionPaths(profile, matter, 20), expected('lifx-matter-wifi'));
  assert.deepEqual(detectAdoptionPaths(profile, {...matter, attributes: {}}, 20), []);
  assert.deepEqual(detectAdoptionPaths(profile, {...matter, signal: 'other'}, 20), []);
  assert.deepEqual(detectAdoptionPaths(profile, wifi, 30), []);
  assert.deepEqual(detectAdoptionPaths({...profile, rules: [profile.rules[0], profile.rules[0]]}, wifi, 20),
    expected('lifx-legacy-softap'));
});
