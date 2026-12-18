// SPDX-License-Identifier: MIT
// Draft WebMCP bridge. Callers supply reviewed application and service records.
import {parseUniqueJson} from './unique-json.js';
type Fields = Record<string, unknown>;
type Check = (schema: Fields, value: unknown) => boolean;
type Operation = {
  description: { purpose: string };
  pattern: string;
  effects?: string[];
  input: Fields;
  output: Fields;
};
type Task = {
  contract: string; revision: string; operation: string;
  confirmation: boolean; permissions: string[];
};
export interface WebMcpInvocation {
  schema: 'org.ozma.interaction/1'; kind: 'invoke'; app_id: string; revision: string;
  request_id: string; task: string; arguments: Fields;
}
type Descriptor = {
  description: string; inputSchema: Fields; outputSchema: Fields;
  annotations: { readOnlyHint: boolean; consequentialHint: boolean };
};
type Execute = (args: Fields, options: { signal: AbortSignal }) => Promise<unknown>;
type Authorize = (request: WebMcpInvocation, requirements: Task, signal: AbortSignal) => Promise<boolean>;
type Registration = { name: string; execute: Execute } &
  (Descriptor | { naturalLanguageProperties: Descriptor });
type Registrar = {
  registerTool(tool: Registration, options: { signal: AbortSignal }): void | Promise<void>;
};
export interface WebMcpTool {
  name: string; origin: string; source?: unknown; window?: unknown;
  inputSchema: unknown; outputSchema: unknown;
}
export interface WebMcpHost {
  toolManager?: Registrar;
  modelContext?: Partial<Registrar> & {
    getTools?(): Promise<WebMcpTool[]>;
    executeTool?(tool: WebMcpTool, args: Fields, options: { signal: AbortSignal }): Promise<string>;
  };
}

function record(value: unknown): value is Fields {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function interactionId(value: unknown): value is string {
  // At most two UTF-16 code units per code point; bound the expansion below.
  if (typeof value !== 'string' || value.length > 256) return false;
  const length = [...value].length;
  return length >= 1 && length <= 128 && !/[\u0000-\u001f]/u.test(value);
}

// JSON object order isn't part of a schema's identity. Array order is retained.
function same(a: unknown, b: unknown): boolean {
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((v, i) => same(v, b[i]));
  }
  if (record(a) && record(b)) {
    return Object.keys(a).length === Object.keys(b).length &&
      Object.keys(a).every(k => Object.hasOwn(b, k) && same(a[k], b[k]));
  }
  return a === b;
}

/** Bind exactly one allowlisted task. Never auto-publish a service catalog. */
export function webMcpBinding(
  app: { schema: string; app_id: string; revision: string; tasks: Record<string, Task> },
  service: { schema: string; id: string; revision: string; operations: Record<string, Operation> },
  name: string, validate: Check,
) {
  const task = app.tasks[name];
  if (!name.length || name.length > 128 || /[^a-zA-Z0-9_.-]/.test(name) ||
      app.schema !== 'org.ozma.application/1' || service.schema !== 'org.ozma.service-contract/1' ||
      !Object.hasOwn(app.tasks, name) || !task || task.contract !== service.id ||
      task.revision !== service.revision || !Object.hasOwn(service.operations, task.operation)) {
    throw new Error('Unresolved WebMCP task');
  }
  const op = service.operations[task.operation]!;
  if (!record(op.input) || op.input.type !== 'object' || !record(op.output) ||
      !['read', 'write', 'call'].includes(op.pattern)) throw new Error('Unsupported WebMCP signature');
  const read = op.pattern === 'read' && Array.isArray(op.effects) && op.effects.length === 0;
  const policy = structuredClone(task);
  const identity = { app_id: app.app_id, revision: app.revision, task: name };
  const descriptor: Descriptor = structuredClone({
    description: op.description.purpose, inputSchema: op.input, outputSchema: op.output,
    annotations: { readOnlyHint: read, consequentialHint: !read || policy.confirmation },
  });
  function input(value: Fields): Fields {
    if (!record(value) || !validate(descriptor.inputSchema, value)) throw new Error('Invalid WebMCP input');
    return structuredClone(value);
  }
  function output(value: unknown): unknown {
    if (!validate(descriptor.outputSchema, value)) throw new Error('Invalid WebMCP output');
    return value;
  }
  return {
    async register(host: WebMcpHost, lifetime: AbortSignal, authorize: Authorize,
      dispatch: (request: WebMcpInvocation, requirements: Task, signal: AbortSignal) => Promise<unknown>) {
      lifetime.throwIfAborted();
      const execute: Execute = async (args, options) => {
        const signal = AbortSignal.any([lifetime, options.signal]);
        signal.throwIfAborted();
        const invocation: WebMcpInvocation = { ...identity, schema: 'org.ozma.interaction/1',
          kind: 'invoke', request_id: crypto.randomUUID(), arguments: input(args) };
        let result: unknown;
        try {
          if (await authorize(structuredClone(invocation), structuredClone(policy), signal) !== true) {
            throw new Error('Denied');
          }
          signal.throwIfAborted();
          result = await dispatch(invocation, structuredClone(policy), signal);
        } catch {
          throw new Error('Ozma task unsuccessful');
        }
        signal.throwIfAborted();
        return output(result);
      };
      const properties = structuredClone(descriptor);
      if (host.toolManager?.registerTool) {
        await host.toolManager.registerTool({ name, naturalLanguageProperties: properties, execute }, { signal: lifetime });
        return 'tool-manager';
      }
      if (host.modelContext?.registerTool) {
        await host.modelContext.registerTool({ name, ...properties, execute }, { signal: lifetime });
        return 'document';
      }
      return 'unavailable';
    },

    /** Keep the browser's original handle; never re-resolve by name at invocation time. */
    async bind(host: WebMcpHost, origin: string, source: object, lifetime: AbortSignal) {
      const context = host.modelContext;
      if (!context?.getTools || !context.executeTool) throw new Error('WebMCP discovery unavailable');
      if (!source || origin === 'null' || !origin) throw new Error('Missing document identity');
      lifetime.throwIfAborted();
      const tools = (await context.getTools()).filter(t => t.name === name && t.origin === origin &&
        ('source' in t ? t.source : t.window) === source);
      lifetime.throwIfAborted();
      const tool = tools[0];
      if (!tool || tools.length !== 1 || !same(tool.inputSchema, descriptor.inputSchema) ||
          !same(tool.outputSchema, descriptor.outputSchema)) throw new Error('Unmatched WebMCP tool');
      const execute = context.executeTool.bind(context);
      return async (request: WebMcpInvocation, authorize: Authorize) => {
        lifetime.throwIfAborted();
        if (request.schema !== 'org.ozma.interaction/1' || request.kind !== 'invoke' ||
            request.app_id !== identity.app_id || request.revision !== identity.revision ||
            request.task !== name || !interactionId(request.request_id)) throw new Error('Wrong interaction');
        const args = input(request.arguments);
        if (await authorize(structuredClone(request), structuredClone(policy), lifetime) !== true) throw new Error('Denied');
        lifetime.throwIfAborted();
        const text = await execute(tool, args, { signal: lifetime });
        lifetime.throwIfAborted();
        return output(parseUniqueJson(text));
      };
    },
  };
}
