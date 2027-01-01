// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict'
import test from 'node:test'
import { webInference, type InferenceDemand } from '../src/inference-web.js'

test('reject invalid demand, token shape, stale revision and closed offers before loading', async () => {
  const binding = { offer: 'fixture', revision: 'r1', task: 'classification' as const, labels: 2,
    timeoutMs: 10000, maxTokens: 4, load: async () => { throw Error('unexpected load') } }
  const model = webInference('/runtime/',binding)
  assert.equal(model.capabilities().provider,'web.wasm')
  assert.throws(() => webInference('/runtime/',{ ...binding, labels: 0 }))
  const request: InferenceDemand = { schema: 'org.ozma.inference-demand/1', revision: 'r1', id: 'one',
    task: 'classification', capabilities: ['classification'], input: 2, output: 2, deadline_ms: Date.now()+10000 }
  for (const patch of [{ revision: 'stale' }, { input: 3 }, { output: 1 }, { capabilities: ['other'] }, { deadline_ms: 0 }]) {
    await assert.rejects(model.dispatch([10,11],[0,1],{...request,...patch}), /Incompatible|expired/)
  }
  await assert.rejects(model.infer([1,2],[0,2]), /Invalid token/)
  await assert.rejects(model.infer([1,2],[1,1]), /Invalid token/)
  await assert.rejects(model.infer([1,2,3,4,5],[0,1]), /Incompatible/)
  await model.close()
  await assert.rejects(model.prepare(), /closed/)
})
