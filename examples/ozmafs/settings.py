# SPDX-License-Identifier: MIT
"""Two editable projections of one settings snapshot."""

from __future__ import annotations

import configparser
import io
import json
import tempfile
from pathlib import Path

from ozma_sdk.ozmafs import PinnedFile
from ozma_sdk.ozma_delta import Sessions, SnapshotStore, View

SEED = {'display': {'brightness': 70, 'language': 'en'}, 'serial': 'OZ-1042'}


def validate_display(display):
    if not isinstance(display, dict) or set(display) != {'brightness', 'language'}:
        raise ValueError('invalid display fields')
    brightness, language = display.get('brightness'), display.get('language')
    if type(brightness) is not int or not 0 <= brightness <= 100:
        raise ValueError('brightness must be an integer from 0 to 100')
    if language not in ('en', 'fr', 'de'):
        raise ValueError('unsupported language')
    return dict(display)


def validate(private):
    if not isinstance(private, dict) or set(private) != {'display', 'serial'}:
        raise ValueError('invalid settings')
    serial = private.get('serial')
    if not isinstance(serial, str) or not serial:
        raise ValueError('serial is required')
    return {'display': validate_display(private['display']), 'serial': serial}


def project(private):
    return {'display': dict(private['display'])}


def propose(generation, base, edited, source):
    if source not in ('json', 'ini') or set(edited) != {'display'}:
        raise ValueError('invalid settings proposal')
    validate_display(edited['display'])
    changes = {key: value for key, value in edited['display'].items() if value != base['display'][key]}
    return {'generation': generation, 'base': base, 'source': source, 'changes': changes}


def merge(private, proposals):
    result = {'display': dict(private['display']), 'serial': private['serial']}
    changes = {}
    for proposal in proposals:
        if not isinstance(proposal['changes'], dict) or proposal['source'] not in ('json', 'ini'):
            raise ValueError('invalid settings changes')
        base = proposal['base']['display']
        validate_display({**base, **proposal['changes']})
        for key, value in proposal['changes'].items():
            if private['display'][key] not in (base[key], value):
                raise ValueError('stale settings edit')
            if key in changes and changes[key] != value:
                raise ValueError('conflicting settings edits')
            changes[key] = value
    result['display'].update(changes)
    return validate(result)


def json_export(path: Path, state: dict):
    path.write_text(json.dumps(state, indent=2) + '\n', encoding='utf-8')
    return {'format': 'json'}


def json_read(path: Path, base: dict, metadata: dict):
    del metadata
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict) or set(value) != {'display'}:
        raise ValueError('invalid public settings')
    return value


def ini_text(state):
    parser = configparser.ConfigParser()
    parser['display'] = {key: str(value) for key, value in state['display'].items()}
    stream = io.StringIO()
    parser.write(stream)
    return stream.getvalue()


def ini_export(path: Path, state: dict):
    path.write_text(ini_text(state), encoding='utf-8')
    return {'format': 'ini'}


def ini_read(path: Path, base: dict, metadata: dict):
    del metadata
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(path.read_text(encoding='utf-8'))
    except configparser.Error as error:
        raise ValueError('invalid INI settings') from error
    if parser.defaults() or set(parser.sections()) != {'display'}:
        raise ValueError('invalid INI settings')
    section = parser['display']
    if set(section) != {'brightness', 'language'}:
        raise ValueError('invalid display fields')
    try:
        brightness = int(section['brightness'])
    except ValueError as exc:
        raise ValueError('brightness must be an integer') from exc
    return {'display': {'brightness': brightness, 'language': section['language']}}


def pin_json(point: str, state: dict):
    payload = (json.dumps(state, indent=2) + '\n').encode()
    return [('settings.json', PinnedFile.from_bytes(point, payload))]


def pin_ini(point: str, state: dict):
    return [('settings.ini', PinnedFile.from_bytes(point, ini_text(state).encode()))]


store = SnapshotStore('settings-v1', validate, project, propose, merge)
sessions = Sessions(
    'settings-v1',
    store,
    {
        'json': View('settings.json', json_export, json_read, pin_json),
        'ini': View('settings.ini', ini_export, ini_read, pin_ini),
    },
    editable=('display.brightness', 'display.language'),
)


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / 'settings'
        sessions.init(root, SEED)
        a = sessions.checkout(root, 'alice') / 'settings.json'
        b = sessions.checkout(root, 'bob') / 'settings.ini'
        data = json.loads(a.read_bytes())
        data['display']['brightness'] = 82
        json_export(a, data)
        b.write_text(b.read_text().replace('language = en', 'language = fr'))
        selections = ['alice:json', 'bob:ini']
        preview = sessions.candidate(root, selections)
        result = sessions.candidate(root, selections, publish=True, expected=preview['candidate'])
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
