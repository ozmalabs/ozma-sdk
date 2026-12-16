// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {Ajv2020} from 'ajv/dist/2020.js';
import {webService, WebServiceError} from '@ozma/sdk';

const load = (name: string) => JSON.parse(readFileSync(new URL(`../../spec/${name}.json`, import.meta.url), 'utf8'));
const mapping = load('contracts/ozagia-console-web-draft-1');
const contract = load('contracts/ozagia-console-draft-1');
const ajv = new Ajv2020({strict: false});
const check = (schema: object, value: unknown) => ajv.validate(schema, value) === true;
const api = webService(mapping, contract, check);
const signal = new AbortController().signal;
const id = 'a'.repeat(32);

test('route inventory is pinned; no cross-origin, duplicate or unsafe GET', () => {
  const validate = ajv.compile(load('schemas/core/web-service-draft-1.schema'));
  assert.ok(validate(mapping));
  assert.deepEqual(Object.keys(mapping.routes).sort(), Object.keys(contract.operations).sort());
  for (const patch of [{path:'//other'}, {path:'/../outside'}, {method:'GET'}, {path:'/api/runs/cancel'}]) {
    const bad = structuredClone(mapping);
    Object.assign(bad.routes.submit, patch);
    assert.throws(() => webService(bad, contract, check));
  }
  assert.throws(() => webService({...mapping, revision:'2'}, contract, check));
});

test('stream consumes scoped snapshots only until end', () => {
  const stream = api.stream('events', {id});
  assert.equal(stream.url, `/api/runs/events?id=${id}`);
  const snapshot = {schema:'ozagia.console.run.v1', session:id, state:'running', busy:true};
  assert.throws(() => stream.accept('snapshot', JSON.stringify({...snapshot, session:'b'.repeat(32)})));
  assert.deepEqual(stream.accept('snapshot', JSON.stringify(snapshot)).data, snapshot);
  stream.accept('problem', '{"code":"time_limit","reason":"time_limit"}');
  stream.accept('end', '{"reason":"access_ended"}');
  assert.throws(() => stream.accept('snapshot', JSON.stringify(snapshot)));
});

test('same-origin credentials, CSRF, refusal, no implicit retry after lost reply', async t => {
  const calls: Array<[string, RequestInit]> = [];
  let reply: Response | undefined;
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    calls.push([url, init]);
    if (!reply) throw new Error('lost');
    return reply;
  });
  const post = {signal, approvePost: async () => ({csrf:'test-only'})};
  const body = {request:'Example', idempotency_key:'test-1'};
  await assert.rejects(api.call('submit', body, {signal}), /denied/);
  await assert.rejects(api.call('runs', {token:'forbidden'}, {signal}), /arguments/);
  assert.equal(calls.length, 0);
  await assert.rejects(api.call('submit', body, post), e => e instanceof WebServiceError && e.uncertain);
  assert.equal(calls.length, 1);
  const [url, init] = calls[0]!;
  assert.equal(url, '/api/runs/submit');
  assert.equal(init.mode, 'same-origin');
  assert.equal(init.redirect, 'error');
  assert.equal(new Headers(init.headers).get('X-Ozagia-CSRF'), 'test-only');
  reply = Response.json({ok:false,error:{code:'csrf_failed'}}, {status:403});
  await assert.rejects(api.call('preview', body, post), e => e instanceof WebServiceError && e.code === 'csrf_failed');
  reply = Response.json({schema:'ozagia.console.run_request_created.v1',request:{id},replayed:false},{status:201});
  const result = await api.call('submit', body, post);
  assert.equal((result as {schema:string}).schema, 'ozagia.console.run_request_created.v1');
});
