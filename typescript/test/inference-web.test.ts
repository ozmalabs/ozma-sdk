// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict'
import test from 'node:test'
import { webInference, webModelPack, type InferenceDemand } from '../src/inference-web.js'

test('model pack lifecycle binds integrity, consent, hardware, trial and session ownership', async () => {
  const policy = { id:'example', bytes:3, url:'/pack.zip', cache:'example-v1',
    sha256:'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
    trial:{memoryGiB:4,threads:4,iterations:3,maxMs:200} }
  let now = 0, duration = 200, opens = 0, probes = 0, closes = 0, writes = 0
  let stored: Blob | undefined
  const storage = {
    async match(key: string) { assert.ok(key.endsWith(policy.sha256)); return stored && new Response(stored) },
    async open() { return { async put(_key: string, response: Response) { writes++; stored = await response.blob() } } },
    async delete() { stored = undefined; return true },
  }
  const host = {origin:'https://example.test',memoryGiB:4,threads:4,storage,clock:()=>now}
  const create = () => ({ async load() { opens++ }, async probe() { probes++; now += duration }, close() { closes++ } })
  const manager = webModelPack(policy,host,create)
  const controller = new AbortController()
  const auto = { mode:'auto', source:'saved', signal:controller.signal, persist:false } as const
  assert.equal((await manager.activate(auto)).reason,'missing')
  await assert.rejects(manager.activate({...auto,source:'download'}),/Explicit/)
  assert.throws(()=>webModelPack({...policy,url:'https://other.test/pack'},host,create))
  stored = new Blob(['bad'])
  assert.equal((await manager.activate(auto)).reason,'corrupt')
  assert.equal(opens,0)
  const explicit = { ...auto,mode:'explicit',source:new Blob(['abc']) } as const
  assert.equal((await manager.activate(explicit)).installed,false)
  assert.equal(writes,0)
  assert.equal((await manager.activate({...explicit,persist:true})).installed,true)
  assert.equal(writes,1)
  assert.equal((await webModelPack(policy,{...host,memoryGiB:undefined},create).activate(auto)).reason,'hardware')
  assert.equal(probes,0)
  duration = 201
  assert.equal((await manager.activate(auto)).reason,'slow')
  assert.equal(closes,1)
  duration = 200
  assert.equal((await manager.activate(auto)).reason,'active')
  assert.equal(probes,8)
  controller.abort()
  assert.equal(closes,4)
  await assert.rejects(manager.activate(auto),/cancelled/)
  await manager.remove()
  assert.equal(stored,undefined)
})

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
