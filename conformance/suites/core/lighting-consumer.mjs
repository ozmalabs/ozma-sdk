// SPDX-License-Identifier: MIT
// Standalone consumer of the golden vectors. No Python or runtime bindings.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const { base, cases } = JSON.parse(readFileSync(
  new URL('../../golden/core-lighting-draft.json', import.meta.url), 'utf8',
));

function eligible(input, path) {
  return path.targets.length === 1 && path.targets[0] === input.target
    && path.incarnation === input.incarnation;
}

function install(input) {
  const installed = new Set();
  let setup = 'not-attempted';
  for (const id of input.order) {
    const path = input.paths[id];
    if (!eligible(input, path)) continue;
    if (path.installed) {
      installed.add(id);
    } else if (path.available && input.invoke_grant.includes(id)) {
      setup = input.setup_grant.includes(id) ? path.setup : 'denied';
      if (setup === 'confirmed') installed.add(id);
    }
  }
  return { installed, setup };
}

function invoke(input, installed) {
  const dispatch = [];
  let status = 'unresolved';
  for (const id of input.order) {
    const path = input.paths[id];
    if (!installed.has(id) || !path.available || !eligible(input, path)
      || !input.invoke_grant.includes(id)) continue;
    dispatch.push(id);
    status = path.result;
    if (status !== 'no-effect') break;
  }
  return { dispatch, status };
}

function observedState(input) {
  let latest;
  for (const report of input.observations) {
    if (report.incarnation !== input.incarnation || report.tick > 10) continue;
    if (!latest || report.tick > latest.tick
      || (report.tick === latest.tick && report.id > latest.id)) latest = report;
  }
  return latest?.state ?? null;
}

for (const fixture of cases) {
  test(fixture.id, () => {
    const input = {
      ...base,
      ...fixture,
      paths: Object.fromEntries(Object.entries(base.paths).map(([id, path]) => [
        id, { ...path, ...fixture.paths?.[id] },
      ])),
    };
    const { setup, installed } = install(input);
    assert.deepEqual({ setup, ...invoke(input, installed), observed: observedState(input) }, fixture.expected);
    const reordered = {
      ...input,
      paths: Object.fromEntries(Object.entries(input.paths).reverse()),
      observations: [...input.observations, ...input.observations].reverse(),
    };
    const replay = install(reordered);
    assert.deepEqual({
      setup: replay.setup,
      ...invoke(reordered, replay.installed),
      observed: observedState(reordered),
    }, fixture.expected);
    const offlineReport = { ...input, observations: [] };
    assert.deepEqual(invoke(offlineReport, installed), invoke(input, installed));
  });
}
