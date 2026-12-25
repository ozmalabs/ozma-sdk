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
  assert.throws(() => stream.accept('snapshot', `{"event":"snapshot","data":{"schema":"ozagia.console.run.v1","session":"${id}","session":"${'b'.repeat(32)}","state":"running","busy":true}}`));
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
  reply = Response.json({ok:false,error:{code:'csrf_failed',retryable:true,retry_after_micros:250000}}, {status:403});
  await assert.rejects(api.call('preview', body, post), e => e instanceof WebServiceError && e.code === 'csrf_failed' && e.retryable === true && e.retryAfterMicros === 250000);
  reply = Response.json({ok:false,error:{code:'agent_unavailable'}}, {status:503});
  await assert.rejects(api.call('preview', body, post), e => e instanceof WebServiceError && e.status === 503 && e.code === 'agent_unavailable' && e.uncertain);
  reply = Response.json({ok:false,error:{code:'rate_limited',retryable:true,retry_after_micros:900000}}, {status:429});
  await assert.rejects(api.call('preview', body, post), e => e instanceof WebServiceError && e.status === 429 && e.code === 'rate_limited' && !e.uncertain && e.retryable === true && e.retryAfterMicros === 900000);
  for (const code of ['', ' \t ']) {
    reply = Response.json({ok:false,error:{code,retryable:true,retry_after_micros:900000}}, {status:429});
    await assert.rejects(api.call('preview', body, post), e => e instanceof WebServiceError &&
      e.status === 429 && e.code === 'unexpected_response' && e.uncertain &&
      e.retryable === undefined && e.retryAfterMicros === undefined);
  }
  reply = Response.json({ok:true,error:{code:'rate_limited',retryable:true,retry_after_micros:900000}}, {status:429});
  await assert.rejects(api.call('preview', body, post), e => e instanceof WebServiceError &&
    e.code === 'unexpected_response' && e.uncertain && e.retryable === undefined &&
    e.retryAfterMicros === undefined);
  reply = Response.json({schema:'ozagia.console.run_request_created.v1',request:{id},replayed:false},{status:201});
  const result = await api.call('submit', body, post);
  assert.equal((result as {schema:string}).schema, 'ozagia.console.run_request_created.v1');
  reply = new Response('{"schema":"ozagia.console.run_request_created.v1","request":{"id":"x","id":"y"},"replayed":false}', {status:201, headers:{'content-type':'application/json'}});
  await assert.rejects(api.call('submit', body, post), e => e instanceof WebServiceError && e.uncertain);
  assert.equal(calls.length, 9);
});

test('generic SSE subject mappings bind each provider snapshot to its requested subject', () => {
  const service = {schema:'org.ozma.service-contract/1', id:'fixture-projects', revision:'1', operations:{
    watch:{pattern:'subscribe', input:{type:'object'}, output:{type:'object'}}}};
  const binding = {schema:'org.ozma.web-service/1', contract:'fixture-projects', revision:'1', origin:'same-origin', csrfHeader:'X-CSRF',
    routes:{watch:{method:'GET', path:'/watch', status:200, response:'snapshot-sse', safeGet:true, subject:{input:'project_id', output:'project'}}}};
  const generic = webService(binding, service, () => true);
  const stream = generic.stream('watch', {project_id:'project-a'});
  assert.throws(() => stream.accept('snapshot', '{"project":"project-a","project":"project-b"}'));
  assert.throws(() => stream.accept('snapshot', JSON.stringify({project:'project-b'})));
  const accepted = stream.accept('snapshot', JSON.stringify({project:'project-a'}));
  assert.equal(Reflect.get(accepted.data, 'project'), 'project-a');
});


test('JSON responses bind the configured subject for session and project services', async t => {
  const id = 'a'.repeat(32);
  const project = webService({schema:'org.ozma.web-service/1', contract:'project-service', revision:'1', origin:'same-origin', csrfHeader:'X-CSRF',
    routes:{read:{method:'GET', path:'/project', status:200, response:'json', safeGet:true, subject:{input:'project_id', output:'project'}}}},
  {schema:'org.ozma.service-contract/1', id:'project-service', revision:'1', operations:{read:{pattern:'read', effects:[], input:{type:'object'}, output:{type:'object'}}}}, () => true);
  let response: unknown = {project:'wrong'};
  t.mock.method(globalThis, 'fetch', async () => Response.json(response));
  await assert.rejects(project.call('read', {project_id:'wanted'}, {signal}), e => e instanceof WebServiceError && e.status === 200 && e.code === 'unavailable');
  response = {project:'wanted'};
  assert.deepEqual(await project.call('read', {project_id:'wanted'}, {signal}), {project:'wanted'});
  const run = webService(mapping, contract, check);
  response = {schema:'ozagia.console.run.v1', session:'b'.repeat(32), state:'running', busy:true};
  await assert.rejects(run.call('run', {id}, {signal}), e => e instanceof WebServiceError && e.uncertain);
});
test('GET requires explicit effect-free read evidence and has safe lost-reply certainty', async t => {
  const mapping = {schema:'org.ozma.web-service/1', contract:'safe-read-fixture', revision:'1', origin:'same-origin', csrfHeader:'X-CSRF',
    routes:{read:{method:'GET',path:'/read',status:200,response:'json',safeGet:true}}};
  t.mock.method(globalThis, 'fetch', async () => { throw new Error('lost'); });
  for (const [effects, expectedUncertain] of [[[], false], ['', true], [{length: 0}, true], [undefined, true]] as const) {
    const service = {schema:'org.ozma.service-contract/1', id:'safe-read-fixture', revision:'1', operations:{
      read:{pattern:'read',effects:effects as unknown as string[],input:{type:'object'},output:{type:'object'}}}};
    const api = webService(mapping, service, () => true);
    await assert.rejects(api.call('read', {}, {signal}), e => e instanceof WebServiceError &&
      e.uncertain === expectedUncertain && e.code === (expectedUncertain ? 'uncertain' : 'unavailable'));
  }
  const pure = {schema:'org.ozma.service-contract/1', id:'safe-read-fixture', revision:'1', operations:{
    read:{pattern:'read',effects:[],input:{type:'object'},output:{type:'object'}}}};
  assert.throws(() => webService({...mapping, routes:{read:{...mapping.routes.read, safeGet:undefined}}}, pure, () => true));
});

test('stream keeps the subject used to build its URL when callers reuse arguments', () => {
  const args = {id};
  const first = api.stream('events', args);
  args.id = 'b'.repeat(32);
  const second = api.stream('events', args);
  const snapshot = (session: string) => JSON.stringify({schema:'ozagia.console.run.v1', session, state:'running', busy:true});
  assert.equal(new URL(first.url, 'https://example.invalid').searchParams.get('id'), id);
  assert.throws(() => first.accept('snapshot', snapshot(args.id)), /Invalid stream frame/);
  assert.equal(Reflect.get(first.accept('snapshot', snapshot(id)).data, 'session'), id);
  args.id = id;
  assert.throws(() => second.accept('snapshot', snapshot(id)), /Invalid stream frame/);
  assert.equal(Reflect.get(second.accept('snapshot', snapshot('b'.repeat(32))).data, 'session'), 'b'.repeat(32));
});

test('stream reads query arguments once before validation and URL construction', () => {
  let reads = 0;
  const args = {get id() { return ++reads === 1 ? id : 'b'.repeat(32); }};
  const stream = api.stream('events', args);
  assert.equal(reads, 1);
  assert.equal(stream.url, `/api/runs/events?id=${id}`);
  const snapshot = {schema:'ozagia.console.run.v1', session:id, state:'running', busy:true};
  assert.deepEqual(stream.accept('snapshot', JSON.stringify(snapshot)).data, snapshot);
  assert.throws(() => stream.accept('snapshot', JSON.stringify({...snapshot, session:'b'.repeat(32)})));
  assert.equal(reads, 1);
});

test('JSON media type matching preserves successful replies without retrying writes', async t => {
  const result = {schema:'ozagia.console.run_request_created.v1', request:{id}, replayed:false};
  let type = '';
  let calls = 0;
  t.mock.method(globalThis, 'fetch', async () => {
    calls++;
    return new Response(JSON.stringify(result), {status:201, headers:{'Content-Type':type}});
  });
  const send = () => api.call('submit', {request:'Example', idempotency_key:'test-1'},
    {signal, approvePost:async () => ({localOperator:true as const})});
  for (type of ['Application/JSON', 'application/json ; charset=utf-8']) {
    assert.deepEqual(await send(), result);
  }
  for (type of ['text/json', 'application/jsonp', 'application/problem+json', 'application/json, text/html']) {
    await assert.rejects(send(), e => e instanceof WebServiceError && e.status === 201 && e.uncertain);
  }
  assert.equal(calls, 6);
});
