// SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {Ajv2020} from 'ajv/dist/2020.js';
import {test} from 'node:test';

type JsonObject = Record<string, unknown>;
const read = (path: string) => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8')) as JsonObject;
const fixture = read('../../conformance/golden/application-interaction.json');
const application = fixture.application as JsonObject;
const expectedTasks = application.tasks as JsonObject;
const applicationSchema = read('../../spec/schemas/display/application-draft-1.schema.json');
const identifier = /^[A-Za-z0-9_.:-]{1,128}$/;
const ajv = new Ajv2020({strict: false});
const validateApplication = ajv.compile(applicationSchema);

function record(value: unknown): value is JsonObject {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

// Independent task reader and writer exercise the wire shape directly. The
// registered JSON Schema is checked separately below, so schema validity is
// not mistaken for equality with the reviewed fixture values.
function readTasks(value: unknown): JsonObject {
  assert.ok(record(value), 'application must be an object');
  assert.equal(value.schema, 'org.ozma.application/1');
  assert.ok(record(value.tasks), 'tasks must be an object');
  assert.ok(Object.keys(value.tasks).length > 0);
  for (const [taskId, raw] of Object.entries(value.tasks)) {
    assert.match(taskId, identifier);
    assert.ok(record(raw), `${taskId} must be a task object`);
    const task = raw;
    const required = ['contract', 'revision', 'operation', 'permissions', 'confirmation'];
    const allowed = [...required, 'updates'];
    assert.deepEqual(Object.keys(task).sort(), Object.keys(task).filter(key => allowed.includes(key)).sort());
    for (const key of required.slice(0, 3)) {
      assert.equal(typeof task[key], 'string', `${taskId}.${key} must be a string`);
      assert.match(task[key] as string, identifier);
    }
    assert.equal(typeof task.confirmation, 'boolean', `${taskId}.confirmation must be boolean`);
    assert.ok(Array.isArray(task.permissions), `${taskId}.permissions must be an array`);
    const permissions = task.permissions as unknown[];
    for (const permission of permissions) {
      assert.equal(typeof permission, 'string');
      assert.match(permission as string, identifier);
    }
    assert.equal(new Set(permissions).size, permissions.length, `${taskId}.permissions must be unique`);
    if (Object.hasOwn(task, 'updates')) {
      assert.equal(typeof task.updates, 'string', `${taskId}.updates must be a string when present`);
      assert.match(task.updates as string, identifier);
    }
  }
  return value.tasks;
}

function writeTasks(tasks: JsonObject): string {
  const applicationRecord = {...application, tasks};
  readTasks(applicationRecord);
  return JSON.stringify(applicationRecord);
}

function taskMutation(change: (task: JsonObject) => void, id = 'nodes.list'): JsonObject {
  const result = structuredClone(application) as JsonObject;
  const tasks = result.tasks as JsonObject;
  change(tasks[id] as JsonObject);
  return result;
}

test('golden application tasks pass the registered schema and independent reader/writer', () => {
  assert.equal(validateApplication(application), true, JSON.stringify(validateApplication.errors));
  const tasks = readTasks(structuredClone(application));
  assert.deepEqual(tasks, expectedTasks);
  assert.deepEqual(JSON.parse(writeTasks(tasks)), application);
});

test('tasks require at least one entry and identifiers of 1–128 allowed characters', () => {
  const task = expectedTasks['nodes.list'];
  for (const key of [':list', '_', 'a'.repeat(128)]) {
    const value = {...application, tasks: {[key]: task}};
    assert.equal(validateApplication(value), true);
    assert.deepEqual(JSON.parse(writeTasks(readTasks(value))), value);
  }
  for (const tasks of [{}, {'': task}, {'a/b': task}, {['a'.repeat(129)]: task}]) {
    assert.equal(validateApplication({...application, tasks}), false);
    assert.throws(() => writeTasks(tasks));
  }
});

test('reader and registered schema reject renamed task fields and non-boolean confirmation', () => {
  const renamed = taskMutation(task => {
    task.operationName = task.operation;
    delete task.operation;
  });
  assert.throws(() => readTasks(renamed));
  assert.equal(validateApplication(renamed), false);

  for (const confirmation of ['false', 0, null]) {
    const bad = taskMutation(task => { task.confirmation = confirmation; });
    assert.throws(() => readTasks(bad));
    assert.equal(validateApplication(bad), false);
  }
});

test('optional updates preserve absent versus present values', () => {
  const absent = taskMutation(task => { delete task.updates; });
  assert.deepEqual(JSON.parse(writeTasks(readTasks(absent))), absent);
  assert.equal(validateApplication(absent), true);

  const empty = taskMutation(task => { task.updates = ''; }, 'nodes.inspect');
  assert.throws(() => readTasks(empty));
  assert.equal(validateApplication(empty), false);
});

test('permissions are unique identifier arrays; schema acceptance differs from fixture equality', () => {
  const missing = taskMutation(task => { delete task.permissions; });
  assert.throws(() => readTasks(missing));
  assert.equal(validateApplication(missing), false);
  const duplicate = taskMutation(task => { task.permissions = ['nodes.read', 'nodes.read']; });
  assert.throws(() => readTasks(duplicate));
  assert.equal(validateApplication(duplicate), false);

  const wrongType = taskMutation(task => { task.permissions = 'nodes.read'; });
  assert.throws(() => readTasks(wrongType));
  assert.equal(validateApplication(wrongType), false);

  // The registered schema permits an empty permission list. It is valid schema
  // data, but differs from the golden task and is not treated as fixture-equal.
  const emptyPermissions = taskMutation(task => { task.permissions = []; });
  assert.doesNotThrow(() => readTasks(emptyPermissions));
  assert.equal(validateApplication(emptyPermissions), true);
  assert.notDeepEqual((emptyPermissions.tasks as JsonObject)['nodes.list'], expectedTasks['nodes.list']);
});
