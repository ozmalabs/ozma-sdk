# SPDX-License-Identifier: MIT
"""Deliberately faulty round-trip adapters. Usage: faulty.py MODE OPERATION DIALECT.

drop       re-serializes after discarding members it does not recognise
passthru   carries every byte through, so unrecognised constructs are accepted
constant   recovers bytes but observes a remembered fixture, under a declared interpreter
raw        recovers bytes and observes document values without declaring evidence
attested   like raw, but declares a named validator for its observations
"""
import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'tools'))
from terminal_graph import native_observation as terminal_observation
from service_dispatch import TEXT_OBSERVERS


def native_observation(dialect, data):
    observe = TEXT_OBSERVERS.get(dialect)
    return observe(data) if observe else terminal_observation(dialect, data)

ROUNDTRIP = Path(__file__).resolve().parents[4] / 'conformance/roundtrip'
FIXTURES = ROUNDTRIP / 'fixtures'
PROFILES = json.loads((ROUNDTRIP / 'profiles.json').read_text())


def unknown(value):
    # Keep opaque provider extensions such as `future_extension`; remove only
    # deliberately unknown obligations used by the reject vectors.
    return isinstance(value, str) and value.startswith(('future_required', 'future-required-'))


def discard(value):
    if isinstance(value, dict):
        return {k: discard(v) for k, v in value.items() if not unknown(k) and not unknown(v)}
    if isinstance(value, list):
        return [discard(v) for v in value if not unknown(v) and not (isinstance(v, dict) and any(map(unknown, v.values())))]
    return value


def main(mode, operation, dialect):
    data = sys.stdin.buffer.read()
    if operation == 'evidence':
        if mode == 'attested':
            return json.dumps({'kind': 'validator', 'name': 'example-validator 1.0'}).encode()
        if mode == 'constant':
            return json.dumps({'kind': 'interpreter', 'name': 'example-interpreter'}).encode()
        sys.exit(2)
    if dialect not in PROFILES:
        sys.exit(2)
    text = PROFILES[dialect].get('codec') == 'text'
    if operation == 'import':
        if mode == 'drop' and text:
            data = b''.join(l for l in data.splitlines(keepends=True) if b'future' not in l.lower())
        elif mode == 'drop':
            doc = json.loads(data)
            if discard(doc) != doc:
                data = (json.dumps(discard(doc), indent=2) + '\n').encode()
        return base64.b64encode(data)
    source = base64.b64decode(data)
    if operation == 'export':
        return source
    if operation == 'observe':
        if mode == 'constant':
            source = (FIXTURES / PROFILES[dialect]['fixture']).read_bytes()
        return json.dumps(native_observation(dialect, source)).encode() if text else source
    sys.exit(2)


if __name__ == '__main__':
    sys.stdout.buffer.write(main(*sys.argv[1:]))
