# SPDX-License-Identifier: MIT
"""Run a native source-codec adapter against the shared fixture catalog."""
import json
from decimal import Decimal
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EVIDENCE_KINDS = ('validator', 'interpreter', 'compiler', 'renderer')


class CheckFailed(ValueError):
    def __init__(self, report):
        super().__init__(json.dumps(report, indent=2))
        self.report = report


def run(command, op, dialect, data):
    try:
        return subprocess.run([*command, op, dialect], input=data, capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise ValueError(f'{op} {dialect}: adapter timed out')
    except OSError as error:
        raise ValueError(f'{op} {dialect}: adapter could not run: {error}')


def invoke(command, op, dialect, data, reject=False):
    result = run(command, op, dialect, data)
    if reject:
        if result.returncode != 2 or result.stdout:
            raise ValueError(f'{dialect}: unsupported export must exit 2 with no output')
    elif result.returncode:
        raise ValueError(f'{op} {dialect}: {result.stderr.decode(errors="replace")}')
    return result.stdout


def parse_json(data):
    # Preserve JSON type identity (in particular false != 0), array order,
    # extension members and numeric precision. Reject duplicate keys.
    def obj(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError('duplicate JSON member')
        return dict(pairs)

    def invalid(token):
        raise ValueError(token)

    return json.loads(data, parse_int=Decimal, parse_float=Decimal,
                      object_pairs_hook=obj, parse_constant=invalid)


def normalize(value):
    if isinstance(value, dict):
        return ('object', {k: normalize(v) for k, v in value.items()})
    if isinstance(value, list):
        return ('array', [normalize(v) for v in value])
    return (type(value).__name__, value)


def pointer_value(doc, pointer):
    value = doc
    for part in pointer[1:].split('/'):
        key = part.replace('~1', '/').replace('~0', '~')
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def outcome(status, detail=None, **extra):
    return dict(status=status, **({'detail': detail} if detail else {}), **extra)


def import_state(command, dialect, source):
    ir = invoke(command, 'import', dialect, source)
    if not ir:
        raise ValueError('empty intermediate state')
    return ir


def source_recovery(command, dialect, profile, source, ir):
    restored = invoke(command, 'export', dialect, ir)
    rule = profile['equality']
    if rule == 'bytes':
        equal = restored == source
    elif rule == 'json-value':
        equal = normalize(parse_json(source)) == normalize(parse_json(restored))
    else:
        raise ValueError(f'unsupported comparison {rule}')
    if not equal:
        raise ValueError(f'changed native state ({rule})')
    return ir


def observations_match(command, dialect, ir, expected):
    doc = parse_json(invoke(command, 'observe', dialect, ir))
    for pointer, value in expected.items():
        try:
            actual = pointer_value(doc, pointer)
        except (KeyError, IndexError, TypeError, ValueError):
            raise ValueError(f'missing observable {pointer}')
        if normalize(actual) != normalize(value):
            raise ValueError(f'changed observable {pointer}')


def declared_evidence(command, dialect):
    """Return the adapter's attested observation source, or None."""
    result = run(command, 'evidence', dialect, b'')
    if result.returncode or not result.stdout:
        return None
    evidence = parse_json(result.stdout)
    if (not isinstance(evidence, dict) or evidence.get('kind') not in EVIDENCE_KINDS
            or not isinstance(evidence.get('name'), str) or not evidence['name']):
        raise ValueError('malformed evidence declaration')
    return evidence


def interpretation(command, dialect, profile, ir):
    observations_match(command, dialect, ir, profile['observe'])
    # A second vector with different values detects observations that are
    # constant or remembered rather than derived from the supplied IR.
    probe = profile['probe']
    probe_ir = invoke(command, 'import', dialect, (HERE / 'fixtures' / probe['fixture']).read_bytes())
    observations_match(command, dialect, probe_ir, probe['observe'])
    evidence = declared_evidence(command, dialect)
    if evidence is None:
        return outcome('self-reported', 'adapter declared no evidence source')
    return outcome('qualified', evidence=evidence)


def reject_vector(command, dialect, source, vector):
    """Pass only if the adapter refuses the unrecognised required construct."""
    data = (HERE / 'fixtures' / vector['fixture']).read_bytes()
    if data == source or vector['token'].encode() not in data:
        raise ValueError(f'{vector["fixture"]}: vector does not carry its construct')
    imported = run(command, 'import', dialect, data)
    if imported.returncode == 2 and not imported.stdout:
        return 'rejected at import'
    if imported.returncode:
        raise ValueError(f'{vector["fixture"]}: import must exit 0 or 2 with no output')
    exported = run(command, 'export', dialect, imported.stdout)
    if exported.returncode == 2 and not exported.stdout:
        return 'rejected at export'
    if exported.returncode:
        raise ValueError(f'{vector["fixture"]}: export must exit 0 or 2 with no output')
    if vector['token'].encode() not in exported.stdout:
        raise ValueError(f'{vector["fixture"]}: exported without {vector["construct"]}')
    if exported.stdout != data:
        raise ValueError(f'{vector["fixture"]}: exported changed bytes instead of refusing')
    raise ValueError(f'{vector["fixture"]}: accepted unrecognised {vector["construct"]}')


def reject_rather_than_drop(command, dialect, profile, source, ir):
    results = [reject_vector(command, dialect, source, v) for v in profile['reject']]
    if ir is None:
        raise ValueError('cross-dialect export not checked: fixture import failed')
    invoke(command, 'export', 'example.unsupported/' + dialect, ir, reject=True)
    results.append('rejected cross-dialect export')
    return outcome('pass', vectors=results)


def check(command, profiles=None):
    """Return a per-profile report; raise CheckFailed if any outcome fails."""
    if profiles is None:
        profiles = parse_json((HERE / 'profiles.json').read_text())
    report = {}
    for dialect, profile in profiles.items():
        source = (HERE / 'fixtures' / profile['fixture']).read_bytes()
        row, ir = {}, None
        try:
            ir = import_state(command, dialect, source)
            source_recovery(command, dialect, profile, source, ir)
            row['source-recovery'] = outcome('pass')
        except ValueError as error:
            row['source-recovery'] = outcome('fail', str(error))
        if ir is None:
            row['interpretation'] = outcome('fail', 'no intermediate state')
        else:
            try:
                row['interpretation'] = interpretation(command, dialect, profile, ir)
            except ValueError as error:
                row['interpretation'] = outcome('fail', str(error))
        try:
            row['reject-rather-than-drop'] = reject_rather_than_drop(command, dialect, profile, source, ir)
        except ValueError as error:
            row['reject-rather-than-drop'] = outcome('fail', str(error))
        report[dialect] = row
    if any(r['status'] == 'fail' for row in report.values() for r in row.values()):
        raise CheckFailed(report)
    return report


if __name__ == '__main__':
    try:
        print(json.dumps(check(sys.argv[1:] or [sys.executable, str(HERE / 'reference.py')]), indent=2))
    except CheckFailed as failed:
        print(json.dumps(failed.report, indent=2))
        sys.exit(1)
