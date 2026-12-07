# SPDX-License-Identifier: MIT
"""Reversible JSON concrete-syntax terms; no numeric conversion or key normalization."""
import argparse
from decimal import Decimal
from copy import deepcopy
import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator, validators


def is_integer(checker, value):
    if isinstance(value, Decimal):
        return value.is_finite() and value == value.to_integral_value()
    return Draft202012Validator.TYPE_CHECKER.is_type(value, 'integer')


ContractValidator = validators.extend(Draft202012Validator, type_checker=
    Draft202012Validator.TYPE_CHECKER.redefine('integer', is_integer))

SCHEMAS = Path(__file__).resolve().parents[1] / 'spec/schemas/core'
IR = 'org.ozma.contract-ir/1'
NATIVE = 'org.ozma.service-contract/1'
TOKEN = re.compile(r'(?P<string>"(?:[^"\\\x00-\x1f]|\\.)*")|(?P<number>-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)|(?P<literal>true|false|null)|(?P<space>[ \t\n\r]+)|(?P<punct>[{}\[\],:])', re.ASCII)


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'ambiguous native member: {key}')
        result[key] = value
    return result


def validate(schema, document):
    ContractValidator(json.loads((SCHEMAS / schema).read_text())).validate(document)


def name_members(term, language, path=()):
    """Group member values under semantic constructors without duplicating values."""
    if term['op'] == 'json:array':
        for child in term['args']:
            if child['op'] in ('json:object', 'json:array'):
                name_members(child, language, (*path, '[]'))
    if term['op'] != 'json:object':
        return
    children = iter(term['args'])
    grouped = []
    for key in children:
        if key['op'] != 'json:string':
            grouped.append(key)
            continue
        name = json.loads(key['args'][0])
        body = [key]
        for value in children:
            body.append(value)
            if value['op'] not in ('json:punct', 'json:space'):
                break
        name_members(value, language, (*path, name))
        op = 'json:member'
        if language == NATIVE:
            if path == ('operations',):
                op = 'ozma:operation'
            elif len(path) == 2 and path[0] == 'operations':
                op = 'ozma:' + name
        elif language == 'openapi/3.1' and len(path) == 2 and path[0] == 'paths':
            if name in ('get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'):
                op = 'openapi:operation'
        grouped.append({'op': op, 'args': body})
    term['args'] = grouped


def check_decision(operation):
    decision = operation['decision']
    for case in decision['cases']:
        if case['when'].keys() - decision['facts'].keys():
            raise ValueError('decision references undeclared facts')
    for outcome in [case['then'] for case in decision['cases']] + [decision['otherwise']]:
        if 'return' in outcome:
            ContractValidator(operation['output']).validate(outcome['return'])
        else:
            if outcome['fail'] not in operation['failures']:
                raise ValueError('decision references undeclared failure')
            ContractValidator(operation['failures'][outcome['fail']]).validate(outcome['payload'])


def evaluate_decision(decision, facts):
    """Apply ordered rules to a possibly partial snapshot of observed facts."""
    if facts.keys() - decision['facts'].keys() or any(type(v) is not bool for v in facts.values()):
        raise ValueError('expected declared boolean facts')
    for case in decision['cases']:
        guard = case['when']
        if any(name in facts and facts[name] != value for name, value in guard.items()):
            continue
        missing = guard.keys() - facts.keys()
        if missing:
            raise ValueError('missing decision facts: ' + ', '.join(sorted(missing)))
        return deepcopy(case['then'])
    return deepcopy(decision['otherwise'])


def lower(source, language):
    # Validate grammar before retaining the original tokens. Foreign JSON may
    # contain repeated keys and integers wider than the host numeric types.
    json.loads(source, parse_int=str, parse_float=str)
    if language == NATIVE:
        document = json.loads(source, object_pairs_hook=unique, parse_float=Decimal)
        validate('service-contract-v1.schema.json', document)
        for operation in document['operations'].values():
            if 'decision' in operation:
                check_decision(operation)
    stack = [[]]
    pos = 0
    while pos < len(source):
        token = TOKEN.match(source, pos)
        if token is None:
            raise ValueError(f'invalid JSON token at {pos}')
        text = token.group()
        pos = token.end()
        if text in ('{', '['):
            children = []
            stack[-1].append({'op': 'json:object' if text == '{' else 'json:array', 'args': children})
            stack.append(children)
        elif text in ('}', ']'):
            stack.pop()
        else:
            stack[-1].append({'op': 'json:' + token.lastgroup, 'args': [text]})
    for term in stack[0]:
        name_members(term, language)
    result = {'schema': IR, 'language': language, 'root': {'op': 'json:document', 'args': stack[0]}}
    validate('contract-ir-v1.schema.json', result)
    return result


def raise_json(ir):
    validate('contract-ir-v1.schema.json', ir)

    def render(term):
        op, args = term['op'], term['args']
        wrappers = {'json:document': ('', ''), 'json:object': ('{', '}'), 'json:array': ('[', ']')}
        if op == 'json:member' or op.startswith(('ozma:', 'openapi:')):
            wrappers[op] = ('', '')
        if op in wrappers and all(isinstance(a, dict) for a in args):
            left, right = wrappers[op]
            return left + ''.join(render(a) for a in args) + right
        if len(args) == 1 and isinstance(args[0], str):
            return args[0]
        raise ValueError(f'unsupported JSON term {op}')

    source = render(ir['root'])
    if lower(source, ir['language']) != ir:
        raise ValueError('invalid constructor or token placement')
    return source


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['import-json', 'export-json'])
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--language', default=NATIVE)
    args = parser.parse_args()
    text = args.input.read_bytes().decode('utf-8')
    result = (json.dumps(lower(text, args.language), ensure_ascii=True) if args.operation == 'import-json'
              else raise_json(json.loads(text, object_pairs_hook=unique)))
    args.output.write_bytes(result.encode('utf-8'))
