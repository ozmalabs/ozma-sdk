# SPDX-License-Identifier: MIT
"""Offline draft-1 joins and reversible bindings. Never dispatch an action."""
import json
from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator as Validator
from referencing import Registry, Resource
from schema_registry import load_registry


def schema(name):
    base = Path(__file__).resolve().parents[1] / 'spec/schemas'
    return json.loads((base / (name + '.schema.json')).read_text())


APP = schema('display/application-draft-1')
HINTS = schema('display/presentation-hints-draft-1')
EVENT = schema('display/interaction-draft-1')
SERVICE = schema('core/service-contract-v1')
WIDGET = schema('display/ir-v1')
def offline_registry():
    """Use only packaged schema resources from this exact SDK snapshot."""
    paths = load_registry(Path(__file__).resolve().parents[1] / 'spec')
    resources = {p: Resource.from_contents(json.loads(p.read_text()))
                 for p in set(paths.values()) if p and p.name.endswith('.schema.json')}
    return Registry().with_resources((key, resources[p]) for key, p in paths.items() if p in resources)


OFFLINE = offline_registry()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _json_equal(left, right):
    """Compare JSON values while keeping booleans distinct from numbers."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is bool and type(right) is bool and left is right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return (left.keys() == right.keys()
                and all(_json_equal(left[key], right[key]) for key in left))
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_json_equal(a, b) for a, b in zip(left, right))
    return type(left) is type(right) and left == right


class Application:
    def __init__(self, app, contracts, hints=None):
        Validator(APP).validate(app)
        self.identity = {key: app[key] for key in ('app_id', 'revision')}
        self.tasks = app['tasks']
        self.slots = app['state']
        self.operations = {}
        self.commands = {}
        catalog = {}
        for contract in contracts:
            Validator(SERVICE).validate(contract)
            key = contract['id'], contract['revision']
            require(key not in catalog, 'ambiguous service')
            catalog[key] = contract['operations']
        for name, task in self.tasks.items():
            ops = catalog.get((task['contract'], task['revision']), {})
            require(task['operation'] in ops, 'unresolved operation')
            op = ops[task['operation']]
            signature = op['input']
            if isinstance(signature, dict) and 'type' in signature:
                types = signature['type']
                require('object' in (types if isinstance(types, list) else [types]),
                        'named argument projection required')
            require(signature is not False, 'impossible operation input')
            self.operations[name] = op
            if 'updates' in task:
                slot = self.slots.get(task['updates'], {})
                require(slot.get('owner') == 'service' and slot['value'] == op['output'],
                        'incompatible result binding')
        if hints is None:
            return
        Validator(HINTS).validate(hints)
        self.check_identity(hints)
        for hint in hints['bindings']:
            name = hint['task']
            require(name in self.tasks, 'unknown task')
            if hint['surface'] == 'cli':
                path = hint['command']
                for other in self.commands.values():
                    prefix = min(len(path), len(other['command']))
                    require(other['command'][:prefix] != path[:prefix], 'ambiguous command')
                require(name not in self.commands, 'duplicate CLI binding')
                spec = self.operations[name]['input']
                fields = set(hint['positional'])
                require(isinstance(spec, dict) and spec.get('type') == 'object' and
                        spec.get('additionalProperties') is False and
                        set(spec.get('required', [])) == fields == set(spec.get('properties', {})),
                        'positional profile requires closed, required arguments')
                self.commands[name] = hint

    def check_identity(self, record):
        require(all(record[k] == v for k, v in self.identity.items()), 'wrong application revision')

    def openrpc(self, *, extended=True):
        """Project task definitions. Keep policy and service bindings in x- metadata."""
        methods = []
        for name in self.tasks:
            op = self.operations[name]
            spec = op['input']
            require(isinstance(spec, dict) and spec.get('type') == 'object' and
                    spec.get('additionalProperties') is False and
                    set(spec) <= {'type', 'properties', 'required', 'additionalProperties'} and
                    set(spec.get('required', [])) <= spec.get('properties', {}).keys() and
                    not name.startswith('rpc.'), 'unsupported method signature')
            params = [{'name': key, 'schema': value, 'required': key in spec.get('required', [])}
                      for key, value in spec.get('properties', {}).items()]
            methods.append({'name': name, 'paramStructure': 'by-name', 'params': params,
                            'result': {'name': 'value', 'schema': op['output']},
                            'x-ozma-task': self.tasks[name]})
        document = {'openrpc': '1.3.2', 'info': {'title': self.identity['app_id'],
                                                'version': self.identity['revision']},
                    'methods': methods}
        if extended:
            document['x-ozma-state'] = self.slots
        else:
            for method in methods:
                del method['x-ozma-task']
        return deepcopy(document)

    @classmethod
    def from_openrpc(cls, document, contracts, *, mapping=None):
        if mapping is not None:
            model = cls(mapping, contracts)
            require(any(_json_equal(document, projection) for projection in
                        (model.openrpc(), model.openrpc(extended=False))),
                    'external signature or policy disagrees with trusted mapping')
            return deepcopy(mapping)
        require('x-ozma-state' in document and 'methods' in document and 'info' in document,
                'missing trusted application mapping')
        tasks = {}
        for method in document['methods']:
            require('x-ozma-task' in method and method.get('name') not in tasks, 'missing or ambiguous task')
            tasks[method['name']] = method['x-ozma-task']
        app = {'schema': 'org.ozma.application/1', 'app_id': document['info']['title'],
               'revision': document['info']['version'], 'state': document['x-ozma-state'], 'tasks': tasks}
        model = cls(app, contracts)
        require(_json_equal(model.openrpc(), document), 'unsupported or conflicting OpenRPC projection')
        return deepcopy(app)

    def validate(self, event):
        Validator(EVENT).validate(event)
        self.check_identity(event)
        if event['kind'] == 'local':
            slot = self.slots.get(event['slot'], {})
            require(slot.get('owner') == 'local', 'not local state')
            Validator(slot['value'], registry=OFFLINE).validate(event['value'])
            return
        require(event['task'] in self.tasks, 'unknown task')
        op = self.operations[event['task']]
        if event['kind'] == 'invoke':
            Validator(op['input'], registry=OFFLINE).validate(event['arguments'])
        elif event['kind'] == 'return':
            Validator(op['output'], registry=OFFLINE).validate(event['value'])
        else:
            require(event['error'] in op['failures'], 'undeclared failure')
            Validator(op['failures'][event['error']], registry=OFFLINE).validate(event['detail'])

    def replay(self, trace):
        state, pending, seen, updating = {}, {}, set(), set()
        for event in trace:
            self.validate(event)
            kind = event['kind']
            if kind == 'local':
                state[event['slot']] = event['value']
                continue
            key, task = event['request_id'], event['task']
            slot = self.tasks[task].get('updates')
            if kind == 'invoke':
                require(key not in seen, 'duplicate invocation')
                if slot is not None:
                    require(slot not in updating, 'concurrent slot update requires revision evidence')
                    updating.add(slot)
                pending[key] = task
                seen.add(key)
            else:
                require(pending.pop(key, None) == task, 'unmatched outcome')
                if slot is not None:
                    updating.remove(slot)
                    if kind == 'return':
                        state[slot] = event['value']
        return state, pending

    def invoke(self, name, args, request_id):
        event = dict(self.identity, schema='org.ozma.interaction/1', kind='invoke',
                     task=name, arguments=args, request_id=request_id)
        self.validate(event)
        return event

    def as_action(self, event):
        self.validate(event)
        require(event['kind'] == 'invoke', 'expected invocation')
        name = event['task']
        return {'key': name, 'params': deepcopy(event['arguments']), 'permissions': list(self.tasks[name]['permissions'])}

    def from_action(self, action, request_id):
        Validator(WIDGET['$defs']['ActionRef']).validate(action)
        event = self.invoke(action['key'], action.get('params', {}), request_id)
        expected = self.as_action(event)
        require(action == expected, 'noncanonical action; retain original metadata separately')
        return event

    def argv(self, event):
        action = self.as_action(event)
        require(action['key'] in self.commands, 'missing command binding')
        hint = self.commands[action['key']]
        values = [action['params'][field] for field in hint['positional']]
        require(all(isinstance(v, str) and '\0' not in v for v in values), 'string argv only')
        return hint['command'] + ['--'] + values

    def from_argv(self, argv, request_id):
        for name, hint in self.commands.items():
            prefix = hint['command'] + ['--']
            if argv[:len(prefix)] == prefix:
                args = dict(zip(hint['positional'], argv[len(prefix):], strict=True))
                event = self.invoke(name, args, request_id)
                require(self.argv(event) == argv, 'invalid argv')
                return event
        raise ValueError('unknown command')

    def rpc(self, event):
        self.validate(event)
        require(event['kind'] != 'local', 'local events never travel')
        frame = {'jsonrpc': '2.0', 'id': event['request_id']}
        if event['kind'] == 'invoke':
            require(not event['task'].startswith('rpc.'), 'reserved method')
            frame.update(method=event['task'], params=event['arguments'])
        elif event['kind'] == 'return':
            frame['result'] = event['value']
        else:
            frame['error'] = {'code': -32000, 'message': event['error'], 'data': event['detail']}
        return frame

    def from_rpc(self, frame, pending=None):
        require(isinstance(frame, dict) and 'id' in frame, 'expected correlated RPC')
        key = frame['id']
        require(isinstance(key, str), 'expected string request ID')
        if 'method' in frame:
            event = self.invoke(frame['method'], frame.get('params'), key)
        else:
            require(pending is not None and key in pending, 'unknown request')
            event = dict(self.identity, schema='org.ozma.interaction/1', task=pending[key], request_id=key)
            if 'result' in frame:
                event.update(kind='return', value=frame['result'])
            else:
                error = frame.get('error')
                require(isinstance(error, dict) and 'data' in error, 'missing error details')
                event.update(kind='fail', error=error.get('message'), detail=error['data'])
        require(self.rpc(event) == frame, 'outside named-parameter RPC profile')
        return event
