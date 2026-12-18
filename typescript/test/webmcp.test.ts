// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { Ajv2020 } from 'ajv/dist/2020.js';
import { webMcpBinding, type WebMcpHost } from '@ozma/sdk';

const {application, contracts, trace} = JSON.parse(readFileSync(
  new URL('../../conformance/golden/application-interaction.json', import.meta.url), 'utf8'));
const validator = new Ajv2020();
const binding = webMcpBinding(application, contracts[0], 'focus.activate',
  (schema, value) => validator.validate(schema, value) === true);

test('draft registration preserves policy, validates both directions and revokes', async () => {
  const life = new AbortController();
  const options = {signal: new AbortController().signal};
  let calls = 0;
  const host: WebMcpHost = {toolManager: {async registerTool(tool, opts) {
    assert.equal(opts.signal, life.signal);
    assert.ok('naturalLanguageProperties' in tool);
    assert.equal(tool.naturalLanguageProperties.annotations.consequentialHint, true);
    await assert.rejects(tool.execute({node: 1}, options), /input/);
    assert.equal(await tool.execute({node: 'desk'}, options), 'desk');
    await assert.rejects(tool.execute({node: 'invalid-output'}, options), /output/);
    await assert.rejects(tool.execute({node: 'denied'}, options), /Ozma task unsuccessful/);
    await assert.rejects(tool.execute({node: 'forbidden'}, options), /Ozma task unsuccessful/);
    life.abort();
    await assert.rejects(tool.execute({node: 'desk'}, options), /abort/i);
  }}, modelContext: {registerTool() { assert.fail('never register twice'); }}};
  await binding.register(host, life.signal, async req => req.arguments.node !== 'forbidden', async (invocation, policy) => {
    calls++;
    assert.equal(policy.confirmation, true);
    assert.deepEqual(policy.permissions, ['focus.activate']);
    assert.equal(invocation.task, 'focus.activate');
    assert.ok(invocation.request_id);
    if (invocation.arguments.node === 'denied') throw new Error('private detail');
    return invocation.arguments.node === 'desk' ? 'desk' : 1;
  });
  assert.equal(calls, 3);
});

test('reverse binding pins handle and origin; denial, drift and revocation never dispatch', async () => {
  const source = {}, origin = 'https://controller.invalid';
  const op = contracts[0].operations.activate;
  const tool = {origin, source, name: 'focus.activate', inputSchema: op.input, outputSchema: op.output};
  const life = new AbortController();
  let offered = [tool], effects = 0;
  const host = {modelContext: {getTools: async () => offered, async executeTool(handle: unknown) {
    assert.equal(handle, tool);
    effects++;
    return '"desk"';
  }}};
  const run = await binding.bind(host, origin, source, life.signal);
  await assert.rejects(run(trace[5], async () => false), /Denied/);
  await assert.rejects(run(trace[3], async () => true), /Wrong interaction/);
  for (offered of [[tool, tool], [{...tool, origin: 'https://other.invalid'}],
                    [{...tool, source: {}}], [{...tool, outputSchema: {}}]]) {
    await assert.rejects(binding.bind(host, origin, source, life.signal), /Unmatched/);
  }
  assert.equal(effects, 0);
  assert.equal(await run(trace[7], async (_, task) => task.confirmation), 'desk');
  life.abort();
  await assert.rejects(run(trace[7], async () => true), /abort/i);
  assert.equal(effects, 1);
});

test('reverse binding validates schema request ID before authorization', async () => {
  const source = {}, origin = 'https://controller.invalid';
  const op = contracts[0].operations.activate;
  const tool = {origin, source, name: 'focus.activate', inputSchema: op.input, outputSchema: op.output};
  let authorizationCalls = 0, dispatchCalls = 0;
  const host: WebMcpHost = {modelContext: {
    async getTools() { return [tool]; },
    async executeTool() { dispatchCalls++; return '"desk"'; },
  }};
  const run = await binding.bind(host, origin, source, new AbortController().signal);
  for (const request_id of [1, '', 'x'.repeat(129), '😀'.repeat(129), 'bad\nid', 'bad\u0000id']) {
    await assert.rejects(run({...trace[7], request_id}, async () => {
      authorizationCalls++;
      return true;
    }), /Wrong interaction/);
  }
  assert.equal(authorizationCalls, 0);
  assert.equal(dispatchCalls, 0);

  const unicodeBoundary = {...trace[7], request_id: '😀'.repeat(128)};
  assert.equal(await run(unicodeBoundary, async () => {
    authorizationCalls++;
    return true;
  }), 'desk');
  assert.equal(authorizationCalls, 1);
  assert.equal(dispatchCalls, 1);
});

test('reverse WebMCP replies reject duplicate keys and accept distinct nested keys', async () => {
  const service = structuredClone(contracts[0]);
  service.operations.activate.output = {type: 'object'};
  const objectBinding = webMcpBinding(application, service, 'focus.activate',
    (schema, value) => schema.type === 'object' && typeof value === 'object' && value !== null && !Array.isArray(value));
  const source = {}, origin = 'https://controller.invalid';
  const op = service.operations.activate;
  const tool = {origin, source, name: 'focus.activate', inputSchema: op.input, outputSchema: op.output};
  let reply = '';
  const host: WebMcpHost = {modelContext: {
    async getTools() { return [tool]; },
    async executeTool() { return reply; },
  }};
  const run = await objectBinding.bind(host, origin, source, new AbortController().signal);
  reply = '{"key":1,"key":2}';
  await assert.rejects(run(trace[7], async () => true), /Duplicate JSON member/);
  reply = '{"key":1,"\\u006bey":2}';
  await assert.rejects(run(trace[7], async () => true), /Duplicate JSON member/);
  reply = '{"outer":{"left":1,"right":2}}';
  assert.deepEqual(await run(trace[7], async () => true), {outer: {left: 1, right: 2}});
});

test('portable fallback and exact service pin', async () => {
  assert.equal(await binding.register({}, new AbortController().signal, async () => false, async () => assert.fail()), 'unavailable');
  assert.throws(() => webMcpBinding(application, {...contracts[0], revision: 'wrong'}, 'focus.activate', () => true));
});

test('read-only hint requires an actual empty effects array', async () => {
  for (const [effects, expected] of [[[], true], ['', false], [{length: 0}, false], [undefined, false]] as const) {
    const service = structuredClone(contracts[0]);
    service.operations.activate.pattern = 'read';
    service.operations.activate.effects = effects as unknown as string[];
    const readBinding = webMcpBinding(application, service, 'focus.activate',
      (schema, value) => validator.validate(schema, value) === true);
    let hint: boolean | undefined;
    await readBinding.register({toolManager: {async registerTool(tool) {
      hint = tool.naturalLanguageProperties.annotations.readOnlyHint;
    }}}, new AbortController().signal, async () => true, async () => 'desk');
    assert.equal(hint, expected);
  }
});
