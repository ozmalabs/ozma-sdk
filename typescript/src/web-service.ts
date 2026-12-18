// SPDX-License-Identifier: MIT
// Same-origin HTTP/SSE projection. No ambient endpoint selection or automatic retries.
type Fields = Record<string, unknown>;
type Route = {method: 'GET' | 'POST'; path: string; status: 200 | 201; response: 'json' | 'snapshot-sse'; safeGet?: true; subject?: {input: string; output: string}};
type Binding = {schema: string; contract: string; revision: string; csrfHeader: string; origin: string; routes: Record<string, Route>};
type Operation = {pattern: string; input: Fields; output: Fields; effects?: string[]};
type Contract = {schema: string; id: string; revision: string; operations: Record<string, Operation>};
type Check = (schema: Fields, value: unknown) => boolean;

export class WebServiceError extends Error {
  constructor(readonly status: number, readonly code: string, readonly uncertain: boolean,
              readonly retryable?: boolean, readonly retryAfterMicros?: number) {
    super(code);
  }
}

function record(value: unknown): value is Fields {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

// Reject repeated object names before JSON.parse's last-member-wins behavior can
// hide conflicting provider values from schema and subject checks.
function parseUniqueJson(text: string): unknown {
  let i = 0;
  const ws = () => { while (i < text.length && /\s/.test(text[i]!)) i++; };
  const string = (): string => {
    const start = i++;
    while (i < text.length) {
      if (text[i] === '\\') { i += 2; continue; }
      if (text[i++] === '"') return JSON.parse(text.slice(start, i));
    }
    throw new SyntaxError('Invalid JSON string');
  };
  const value = (): void => {
    ws();
    if (text[i] === '{') {
      i++; ws(); const keys = new Set<string>();
      if (text[i] === '}') { i++; return; }
      while (true) {
        ws(); if (text[i] !== '"') throw new SyntaxError('Invalid JSON object');
        const key = string(); if (keys.has(key)) throw new SyntaxError('Duplicate JSON member'); keys.add(key);
        ws(); if (text[i++] !== ':') throw new SyntaxError('Invalid JSON object'); value(); ws();
        const delimiter = text[i++]; if (delimiter === '}') return; if (delimiter !== ',') throw new SyntaxError('Invalid JSON object');
      }
    }
    if (text[i] === '[') {
      i++; ws(); if (text[i] === ']') { i++; return; }
      while (true) { value(); ws(); const delimiter = text[i++]; if (delimiter === ']') return; if (delimiter !== ',') throw new SyntaxError('Invalid JSON array'); }
    }
    if (text[i] === '"') { string(); return; }
    const token = /^(?:true|false|null|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(text.slice(i));
    if (!token) throw new SyntaxError('Invalid JSON value'); i += token[0].length;
  };
  value(); ws(); if (i !== text.length) throw new SyntaxError('Trailing JSON data');
  return JSON.parse(text);
}

/** Provide prevalidated SDK documents and a synchronous non-coercing offline validator. */
export function webService(binding: Binding, service: Contract, check: Check) {
  if (binding.schema !== 'org.ozma.web-service/1' || binding.origin !== 'same-origin' ||
      service.schema !== 'org.ozma.service-contract/1' || binding.contract !== service.id ||
      binding.revision !== service.revision || !binding.csrfHeader.startsWith('X-') ||
      /[^A-Za-z0-9-]/.test(binding.csrfHeader)) throw new Error('Invalid web service binding');
  const routes = new Map<string, {route: Route; op: Operation}>();
  const endpoints = new Set<string>();
  for (const [name, route] of Object.entries(binding.routes)) {
    const op = service.operations[name];
    const key = `${route.method} ${route.path}`;
    if (!Object.hasOwn(service.operations, name) || !op || endpoints.has(key) ||
        !/^\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*$/.test(route.path) ||
        /[^A-Za-z0-9_/-]/.test(route.path) ||
        (route.response === 'snapshot-sse') !== (op.pattern === 'subscribe') ||
        (route.subject && (!route.subject.input || !route.subject.output)) ||
        (route.method === 'GET' && (!['read', 'subscribe'].includes(op.pattern) || route.safeGet !== true))) {
      throw new Error('Incompatible web service route');
    }
    endpoints.add(key);
    routes.set(name, structuredClone({route, op}));
  }
  const csrfHeader = binding.csrfHeader;
  function resolve(name: string, args: Fields) {
    const target = routes.get(name);
    if (!target || !check(target.op.input, args)) throw new Error('Invalid operation or arguments');
    return target;
  }
  function path(route: Route, args: Fields) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(args)) {
      if (!['string', 'number', 'boolean'].includes(typeof value)) throw new Error('Non-scalar query');
      params.set(key, String(value));
    }
    return route.path + (params.size ? `?${params}` : '');
  }
  return {
    async call(name: string, args: Fields, options: {
      signal: AbortSignal;
      approvePost?: (name: string, args: Fields) => Promise<{csrf: string} | {localOperator: true}>;
    }): Promise<unknown> {
      const body = structuredClone(args);
      const {route, op} = resolve(name, body);
      if (route.response !== 'json') throw new Error('Use the event binding');
      const headers: Record<string, string> = {Accept: 'application/json'};
      const post = route.method === 'POST';
      // The reviewed binding selects the verb. Only an explicit empty effect
      // list makes a lost read reply known to be effect-free.
      const write = op.pattern !== 'read' || !Array.isArray(op.effects) || op.effects.length !== 0;
      options.signal.throwIfAborted();
      if (post) {
        const grant = await options.approvePost?.(name, structuredClone(body));
        if (grant && 'csrf' in grant && grant.csrf) headers[csrfHeader] = grant.csrf;
        else if (!grant || !('localOperator' in grant) || grant.localOperator !== true) throw new Error('POST denied');
        headers['Content-Type'] = 'application/json';
      }
      options.signal.throwIfAborted();
      let status = 0;
      try {
        const init = {
          method: route.method, headers, credentials: 'same-origin', mode: 'same-origin', redirect: 'error',
          cache: 'no-store', signal: options.signal, body: post ? JSON.stringify(body) : undefined,
        } as const;
        const response = await fetch(post ? route.path : path(route, body), init);
        status = response.status;
        if (response.headers.get('content-type')?.split(';')[0] !== 'application/json') throw new Error();
        const value = parseUniqueJson(await response.text());
        options.signal.throwIfAborted();
        if (status !== route.status) {
          const failure = value as {ok?: boolean; error?: {code?: string; retryable?: boolean; retry_after_micros?: number}} | null;
          const detail = failure?.error;
          const code = detail?.code;
          const providerError = status >= 400 && failure?.ok === false &&
            typeof code === 'string' && code.trim().length > 0;
          const retryable = providerError && typeof detail?.retryable === 'boolean' ? detail.retryable : undefined;
          const retryAfterMicros = providerError && Number.isSafeInteger(detail?.retry_after_micros) && detail!.retry_after_micros! >= 0
            ? detail!.retry_after_micros : undefined;
          throw new WebServiceError(status, providerError ? code : 'unexpected_response',
            write && !(providerError && status < 500),
            retryable, retryAfterMicros);
        }
        if (!check(op.output, value) || (route.subject && (!record(value) ||
            !Object.hasOwn(value, route.subject.output) ||
            value[route.subject.output] !== body[route.subject.input]))) throw new Error();
        return value;
      } catch (err) {
        if (err instanceof WebServiceError) throw err;
        throw new WebServiceError(status, write ? 'uncertain' : 'unavailable', write);
      }
    },
    stream(name: string, args: Fields) {
      const {route, op} = resolve(name, args);
      if (route.response !== 'snapshot-sse') throw new Error('Expected a subscription');
      const subject = route.subject;
      let ended = false;
      return {
        url: path(route, args),
        accept(event: string, data: string) {
          if (ended) throw new Error('Stream ended');
          const frame = {event, data: parseUniqueJson(data)};
          if (!check(op.output, frame) || (event === 'snapshot' && subject &&
              (!record(frame.data) || !Object.hasOwn(frame.data, subject.output) ||
               frame.data[subject.output] !== args[subject.input]))) {
            throw new Error('Invalid stream frame');
          }
          if (event === 'end') ended = true;
          return frame;
        },
      };
    },
  };
}
