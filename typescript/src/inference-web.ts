// SPDX-License-Identifier: MIT
// Local execution provider for Ozma Inference. The host owns asset verification,
// tokenization and authorization. This module never resolves a remote offer.
import * as ort from 'onnxruntime-web/wasm'

export type WebModel = {
  offer: string; revision: string; maxTokens: number; timeoutMs: number
  load: () => Promise<Uint8Array>
} & ({ task: 'embedding'; width: number } | { task: 'classification'; labels: number })

export type InferenceDemand = {
  schema: 'org.ozma.inference-demand/1'; id: string; revision: string; task: WebModel['task']
  capabilities: string[]; input: number; output: number; deadline_ms: number; preferences?: string | null
}
export type InferenceReceipt = {
  id: string; offer: string; input: number; output: number; elapsed_ms: number; result: string
}

export type PackPolicy = {
  id: string; bytes: number; sha256: string; url: string; cache: string
  trial: { memoryGiB: number; threads: number; iterations: number; maxMs: number }
}
export type PackSession = {
  load(file: Blob): Promise<void>; probe(): Promise<void>; close(): void
}
type PackStorage = {
  match(key: string, options: { cacheName: string }): Promise<Response | undefined>
  open(name: string): Promise<{ put(key: string, response: Response): Promise<void> }>
  delete(name: string): Promise<boolean>
}
type PackHost = {
  origin: string; storage?: PackStorage; memoryGiB?: number; threads?: number
  clock: () => number
}
type Activation = {
  source: 'saved' | 'download' | Blob; mode: 'auto' | 'bundled' | 'explicit'
  persist: boolean; signal: AbortSignal
}

/** Verify immediately before decoding, including cached or transferred bytes. */
export async function verifiedPack(file: Blob, policy: Pick<PackPolicy, 'bytes' | 'sha256'>) {
  if (file.size !== policy.bytes) throw Error('Unexpected pack size')
  const bytes = await file.arrayBuffer()
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
  if (bytes.byteLength !== policy.bytes || Array.from(digest, b => b.toString(16).padStart(2, '0')).join('') !== policy.sha256)
    throw Error('Incorrect model pack')
  return bytes
}

/** One dedicated cache per model. Hosts explicitly supply local hardware evidence. */
export function webModelPack<T extends PackSession>(policy: PackPolicy, host: PackHost, create: () => T) {
  const spec = { ...policy, trial: { ...policy.trial } }
  const { trial } = spec
  const url = new URL(spec.url, host.origin)
  if (!identifier.test(spec.id) || !identifier.test(spec.cache) || !/^[a-f0-9]{64}$/.test(spec.sha256)
    || !bounded(spec.bytes, 2 ** 31 - 1) || !bounded(trial.threads, 1024) || !bounded(trial.memoryGiB, 65536)
    || !bounded(trial.iterations, 100) || !bounded(trial.maxMs, 300000)
    || url.origin !== host.origin || !['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.search || url.hash)
    throw Error('Invalid model pack policy')
  const key = `${url.href}?sha256=${spec.sha256}`
  async function download(signal: AbortSignal) {
    const options = { signal, mode: 'same-origin', redirect: 'error', cache: 'no-store' } as const
    const response = await fetch(url, options)
    if (!response.ok || !response.body) throw Error('Pack unavailable')
    const reader = response.body.getReader(), chunks: Uint8Array<ArrayBuffer>[] = []
    let size = 0
    for (;;) {
      const part = await reader.read()
      if (part.done) break
      size += part.value.byteLength
      if (size > spec.bytes) { await reader.cancel(); throw Error('Pack exceeds size limit') }
      chunks.push(part.value)
    }
    return new Blob(chunks)
  }
  async function activate({ source, mode, persist, signal }: Activation) {
    const check = () => { if (signal.aborted) throw Error('Model activation cancelled') }
    check()
    if (!['auto','bundled','explicit'].includes(mode) || (source !== 'saved' && mode !== 'explicit')) throw Error('Explicit import required')
    const saved = source === 'saved'
    const cached = saved ? await host.storage?.match(key, { cacheName: spec.cache }) : undefined
    check()
    const installed = !!cached
    if (saved && (!installed || mode === 'bundled')) return { installed, reason: installed ? 'bundled' : 'missing' } as const
    if (mode === 'auto' && (!Number.isFinite(host.memoryGiB) || !Number.isFinite(host.threads)
      || host.memoryGiB! < trial.memoryGiB || host.threads! < trial.threads)) return { installed, reason: 'hardware' } as const
    const file = source === 'saved' ? await cached!.blob() : source === 'download' ? await download(signal) : source
    check()
    // Snapshot file-backed imports once so the session and cache see identical bytes.
    let blob: Blob
    try { blob = new Blob([await verifiedPack(file, spec)]) }
    catch (error) {
      if (saved) return { installed, reason: 'corrupt' } as const
      throw error
    }
    check()
    const session = create()
    const stop = () => session.close()
    signal.addEventListener('abort', stop, { once: true })
    try {
      await session.load(blob)
      check()
      let ms: number | undefined
      if (mode === 'auto') {
        await session.probe()
        check()
        const start = host.clock()
        for (let i = 0; i < trial.iterations; i++) { await session.probe(); check() }
        ms = Math.round((host.clock() - start) / trial.iterations)
        if (!Number.isFinite(ms) || ms < 0) throw Error('Invalid trial clock')
        if (ms > trial.maxMs) { signal.removeEventListener('abort', stop); stop(); return { installed, reason: 'slow', ms } as const }
      }
      if (!saved && persist) {
        try {
          if (!host.storage) throw Error('No storage')
          const cache = await host.storage.open(spec.cache)
          check()
          await cache.put(key, new Response(blob))
        } catch {
          check()
          return { installed: false, reason: 'temporary', session } as const
        }
      }
      check()
      return { installed: installed || persist, reason: 'active', session, ms } as const
    } catch (error) {
      signal.removeEventListener('abort', stop)
      if (!signal.aborted) stop()
      throw error
    }
  }
  return { activate, remove: async () => { await host.storage?.delete(spec.cache) } }
}

const identifier = /^[A-Za-z0-9_][A-Za-z0-9_.:/@+-]{0,199}$/
const bounded = (v: number, max: number) => Number.isSafeInteger(v) && v > 0 && v <= max
let runtimeBase: string | undefined
let tail = Promise.resolve()
let sequence = 0

// ONNX Runtime Web shares WASM state within a realm. Serialize across offers,
// including initialization and release; failed runs must not poison the queue.
function serial<T>(work: () => Promise<T>) {
  const run = tail.then(work)
  tail = run.then(() => undefined, () => undefined)
  return run
}

function configure(base: string) {
  const location = (globalThis as { location?: { origin: string } }).location
  if (!location) throw Error('A browser or worker origin is required')
  const url = new URL(base, location.origin)
  if (!['http:', 'https:'].includes(url.protocol) || url.origin !== location.origin || !url.pathname.endsWith('/')
    || url.username || url.password || url.search || url.hash || (runtimeBase && runtimeBase !== url.href)) throw Error('Invalid local WASM binding')
  if (runtimeBase) return
  ort.env.wasm.numThreads = 1
  ort.env.wasm.proxy = false
  ort.env.wasm.wasmPaths = {
    mjs: new URL('ort-wasm-simd-threaded.mjs', url).href,
    wasm: new URL('ort-wasm-simd-threaded.wasm', url).href,
  }
  runtimeBase = url.href
}

function tensor(values: readonly number[], shape: number[]) {
  return new ort.Tensor('int64', BigInt64Array.from(values, BigInt), shape)
}

function pool(hidden: ort.Tensor, count: number, width: number) {
  const values = hidden.data
  if (!(values instanceof Float32Array) || hidden.dims.length !== 3 || hidden.dims[0] !== 1
    || hidden.dims[1] !== count || hidden.dims[2] !== width || values.length !== count * width) throw Error('Invalid hidden state')
  const vector = new Float32Array(width)
  for (let i = 0; i < values.length; i++) vector[i % width] = vector[i % width]! + values[i]!
  let norm = 0
  for (let i = 0; i < width; i++) {
    vector[i] = vector[i]! / count
    norm += vector[i]! ** 2
  }
  if (!Number.isFinite(norm) || !norm) throw Error('Invalid embedding')
  return Float32Array.from(vector, v => v / Math.sqrt(norm))
}

export function webInference(wasmBase: string, binding: WebModel) {
  const model = Object.freeze({ ...binding })
  const size = model.task === 'embedding' ? model.width : model.labels
  if (!['embedding','classification'].includes(model.task) || typeof model.offer !== 'string' || typeof model.revision !== 'string'
    || typeof model.load !== 'function' || !identifier.test(model.offer) || !identifier.test(model.revision)
    || !bounded(model.maxTokens, 8192) || !bounded(size, 16384) || !bounded(model.timeoutMs, 300000)) throw Error('Invalid model binding')
  let session: ort.InferenceSession | undefined
  let closed = false
  const check = (deadline: number) => {
    if (closed || Date.now() >= deadline) throw Error('Inference expired or closed')
  }
  async function open(deadline: number) {
    check(deadline)
    if (session) return session
    configure(wasmBase)
    const bytes = await model.load()
    check(deadline)
    session = await ort.InferenceSession.create(bytes, { executionProviders: ['wasm'], graphOptimizationLevel: 'all' })
    check(deadline)
    return session
  }
  function capabilities() {
    return { provider: 'web.wasm', local: true, offer: model.offer, revision: model.revision,
      task: model.task, context: model.maxTokens, capabilities: [model.task], output: size }
  }
  // An opaque ID is issued per call in this realm. The host may supply the
  // admitted mesh demand instead. Return one vector as a JSON result string.
  async function dispatch(tokens: readonly number[], positions: readonly number[] = [], admitted?: InferenceDemand): Promise<InferenceReceipt> {
    const start = Date.now()
    const demand: InferenceDemand = admitted ? { ...admitted } : {
      schema: 'org.ozma.inference-demand/1', id: `web-${start}-${++sequence}`, revision: model.revision,
      task: model.task, capabilities: [model.task], input: tokens.length, output: size, deadline_ms: start + model.timeoutMs,
    }
    if (Object.keys(demand).some(k => !['schema','id','revision','task','capabilities','input','output','deadline_ms','preferences'].includes(k))
      || (demand.preferences != null && typeof demand.preferences !== 'string')
      || demand.schema !== 'org.ozma.inference-demand/1' || typeof demand.id !== 'string' || !identifier.test(demand.id)
      || demand.revision !== model.revision || demand.task !== model.task || !Array.isArray(demand.capabilities)
      || demand.capabilities.length !== 1 || demand.capabilities[0] !== model.task || demand.input !== tokens.length
      || demand.output !== size || !Number.isSafeInteger(demand.deadline_ms) || demand.deadline_ms > 1e15 || !bounded(tokens.length, model.maxTokens)
      || (model.task === 'classification' ? positions.length !== size : positions.length !== 0)) throw Error('Incompatible inference demand')
    const ids = Array.from(tokens), pos = Array.from(positions)
    if (ids.some(v => !Number.isSafeInteger(v) || v < 0 || v > 2147483647)
      || pos.some((p, i) => !Number.isSafeInteger(p) || p < 0 || p >= ids.length || (i > 0 && p <= pos[i-1]!))) throw Error('Invalid token input')
    const deadline = Math.min(start + model.timeoutMs, demand.deadline_ms)
    return serial(async () => {
      const current = await open(deadline)
      check(deadline)
      const shape = [1, ids.length]
      const feeds: Record<string, ort.Tensor> = {}
      if (model.task === 'embedding') {
        feeds.input_ids = tensor(ids, shape)
        feeds.attention_mask = tensor(ids.map(() => 1), shape)
        if (current.inputNames.includes('token_type_ids')) feeds.token_type_ids = tensor(ids.map(() => 0), shape)
      } else {
        feeds.ids = tensor(ids, shape)
        feeds.positions = tensor(pos, [pos.length])
      }
      const outputs = await current.run(feeds)
      check(deadline)
      const output = outputs[model.task === 'embedding' ? current.outputNames[0]! : 'logits']
      if (!output) throw Error('Missing model output')
      const data = model.task === 'embedding' ? pool(output, ids.length, size) : output.data
      if (!(data instanceof Float32Array) || data.length !== size || !data.every(Number.isFinite)) throw Error('Invalid inference output')
      const result = JSON.stringify(Array.from(data))
      check(deadline)
      return { id: demand.id, offer: model.offer, input: ids.length, output: size,
        elapsed_ms: Math.max(0, Date.now() - start), result }
    })
  }
  return {
    capabilities, dispatch,
    prepare() { const deadline = Date.now() + model.timeoutMs; return serial(async () => { await open(deadline) }) },
    async infer(ids: readonly number[], positions?: readonly number[]) {
      return new Float32Array(JSON.parse((await dispatch(ids, positions)).result))
    },
    close() { closed = true; return serial(async () => { await session?.release(); session = undefined }) },
  }
}
