// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { Ajv2020 } from 'ajv/dist/2020.js';

function readJson(path: string) {
  return JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
}

const validator = new Ajv2020({ ownProperties: true });
validator.addSchema(readJson('../../spec/schemas/display/ir-v1.schema.json'));
const matchesEncoding = validator.compile(
  readJson('../../spec/schemas/display/authoring-package-v1.schema.json'),
);

type Package = {
  kind: 'app' | 'widget-set';
  widgets: Record<string, { id: string; binding: { source?: string }; actions?: { key: string }[] }>;
  bindings?: Record<string, { kind: string }>;
  windows?: Record<string, { widgets: string[] }>;
  representation?: {
    variants?: Record<string, { window?: string; widgets: string[] }>;
    fallback_order?: string[];
  };
};

function referencesResolve(document: Package): boolean {
  const { widgets, kind, bindings = {}, windows = {}, representation = {} } = document;
  const { variants = {}, fallback_order: fallbackOrder = [] } = representation;
  const bindingKinds = new Map(Object.entries(bindings).map(([id, binding]) => [id, binding.kind]));
  const isWidget = (id: string) => Object.hasOwn(widgets, id);

  return Object.entries(widgets).every(([id, widget]) => {
    if (id !== widget.id) return false;
    if (kind === 'widget-set') return true;
    const source = widget.binding.source;
    const sourceKind = source === undefined ? undefined : bindingKinds.get(source);
    return (source === undefined || sourceKind === 'read' || sourceKind === 'subscribe')
      && (widget.actions ?? []).every(({ key }) => bindingKinds.get(key) === 'intent');
  }) && Object.values(windows).every(window => window.widgets.every(isWidget))
    && Object.values(variants).every(variant => {
      const window = variant.window;
      const validWindow = kind === 'app'
        ? window !== undefined && Object.hasOwn(windows, window)
        : window === undefined;
      return validWindow && variant.widgets.every(isWidget);
    }) && fallbackOrder.every(id => Object.hasOwn(variants, id));
}

for (const vector of readJson('../../conformance/golden/authoring-package-draft.json')) {
  test(`authoring: ${vector.name}`, () => {
    const example = readJson(`../../examples/authoring/${vector.example}.json`);
    if (vector.path) {
      const container = vector.path.slice(0, -1).reduce((value: any, key: string) => value[key], example);
      container[vector.path.at(-1)] = vector.value;
    }
    const actual = matchesEncoding(example)
      ? (referencesResolve(example) ? 'valid' : 'reference')
      : 'schema';
    assert.equal(actual, vector.expected);
  });
}
