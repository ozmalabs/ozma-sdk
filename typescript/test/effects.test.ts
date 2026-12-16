// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {webMcpBinding, webService, WebServiceError} from '@ozma/sdk';

const fixture = (name: string) => JSON.parse(readFileSync(
  new URL(`../../conformance/golden/${name}.json`, import.meta.url), 'utf8'));

test('a lost HTTP reply and WebMCP hints use the same effect evidence', async t => {
  const signal = new AbortController().signal;
  t.mock.method(globalThis, 'fetch', async () => { throw new Error('lost'); });
  for (const {operation, readOnly, case: label} of fixture('effect-classification')) {
    const {application, contracts: [service]} = fixture('application-interaction');
    const op = service.operations.inspect;
    delete op.effects;
    Object.assign(op, operation);
    const tool = webMcpBinding(application, service, 'nodes.inspect', () => true);
    let hints;
    await tool.register({toolManager: {registerTool(entry) {
      assert.ok('naturalLanguageProperties' in entry);
      hints = entry.naturalLanguageProperties.annotations;
    }}}, signal, async () => false, async () => assert.fail());
    assert.deepEqual(hints, {readOnlyHint: readOnly, consequentialHint: !readOnly}, label);
    const api = webService({schema:'org.ozma.web-service/1', origin:'same-origin',
      contract:service.id, revision:service.revision, csrfHeader:'X-CSRF',
      routes:{inspect:{method:'POST', path:'/inspect', status:200, response:'json'}}}, service, () => true);
    await assert.rejects(api.call('inspect', {node:'desk'}, {signal, approvePost:async () => ({csrf:'fixture'})}),
      error => error instanceof WebServiceError && error.uncertain === !readOnly, label);
  }
});
