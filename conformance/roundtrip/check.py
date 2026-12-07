# SPDX-License-Identifier: MIT
"""Run a native source-codec adapter against the shared fixture catalog."""
import json
from decimal import Decimal
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def invoke(command, op, dialect, data, reject=False):
    result = subprocess.run([*command, op, dialect], input=data, capture_output=True, timeout=30)
    if reject:
        if result.returncode != 2 or result.stdout:
            raise ValueError(f'{dialect}: unsupported export must exit 2 with no output')
    elif result.returncode:
        raise ValueError(f'{op} {dialect}: {result.stderr.decode(errors="replace")}')
    return result.stdout


def json_value(data):
    # Preserve JSON type identity (in particular false != 0), array order,
    # extension members and numeric precision. Reject duplicate keys.
    def obj(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError('duplicate JSON member')
        return ('object', dict(pairs))

    def normalize(value):
        if isinstance(value, tuple):
            return ('object', {k: normalize(v) for k, v in value[1].items()})
        if isinstance(value, list):
            return ('array', [normalize(v) for v in value])
        return (type(value).__name__, value)

    def invalid(token):
        raise ValueError(token)

    return normalize(json.loads(data, parse_int=Decimal, parse_float=Decimal,
                                object_pairs_hook=obj, parse_constant=invalid))


def check(command, profiles=None):
    if profiles is None:
        profiles = json.loads((HERE / 'profiles.json').read_text())
    for dialect, profile in profiles.items():
        source = (HERE / 'fixtures' / profile['fixture']).read_bytes()
        ir = invoke(command, 'import', dialect, source)
        if not ir:
            raise ValueError(f'{dialect}: empty intermediate state')
        restored = invoke(command, 'export', dialect, ir)
        rule = profile['equality']
        if rule == 'bytes':
            equal = restored == source
        elif rule == 'json-value':
            equal = json_value(source) == json_value(restored)
        else:
            raise ValueError(f'{dialect}: unsupported comparison {rule}')
        if not equal:
            raise ValueError(f'{dialect}: changed native state ({rule})')
        doc = json.loads(invoke(command, 'observe', dialect, ir))
        for pointer, expected in profile['observe'].items():
            value = doc
            for part in pointer[1:].split('/'):
                key = part.replace('~1', '/').replace('~0', '~')
                value = value[int(key)] if isinstance(value, list) else value[key]
            if json.dumps(value, sort_keys=True) != json.dumps(expected, sort_keys=True):
                raise ValueError(f'{dialect}: changed observable {pointer}')
        invoke(command, 'export', 'example.unsupported/' + dialect, ir, reject=True)


if __name__ == '__main__':
    check(sys.argv[1:] or [sys.executable, str(HERE / 'reference.py')])
