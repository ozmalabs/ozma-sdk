# SPDX-License-Identifier: MIT
"""Private Git working-copy projection for device inventory."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .inventory_store import validate_state


def _git(path, *args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(
        {
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_TERMINAL_PROMPT': '0',
            'GIT_NO_REPLACE_OBJECTS': '1',
            'GIT_ALLOW_PROTOCOL': '',
            'GIT_AUTHOR_DATE': '@0 +0000',
            'GIT_COMMITTER_DATE': '@0 +0000',
        }
    )
    env.setdefault('GIT_AUTHOR_NAME', 'Ozma SDK')
    env.setdefault('GIT_AUTHOR_EMAIL', 'ozma-sdk@invalid')
    env.setdefault('GIT_COMMITTER_NAME', 'Ozma SDK')
    env.setdefault('GIT_COMMITTER_EMAIL', 'ozma-sdk@invalid')
    with tempfile.TemporaryDirectory() as home:
        env['HOME'] = home
        env['XDG_CONFIG_HOME'] = home
        result = subprocess.run(
            ['git', '-C', str(path), '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false', *args],
            input=data,
            timeout=30,
            capture_output=True,
            check=False,
            env=env,
        )
    if result.returncode:
        raise ValueError('invalid Git working copy')
    return result.stdout.removesuffix(b'\n')


def _json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8')


def export_copy(path, state) -> str:
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    state = validate_state(state)
    path.mkdir(parents=True)
    try:
        _git(path, 'init', '--quiet', '--template=', '-b', 'main')
        for kind in ('devices', 'locations'):
            (path / kind).mkdir()
            for row in state[kind]:
                (path / kind / f'{row["id"]}.json').write_bytes(_json_bytes(row))
        _git(path, 'add', '--', 'devices', 'locations')
        _git(
            path,
            '-c',
            'user.name=Ozma SDK',
            '-c',
            'user.email=ozma-sdk@invalid',
            '-c',
            'commit.gpgsign=false',
            'commit',
            '--quiet',
            '--allow-empty',
            '-m',
            'Inventory snapshot',
        )
        return _git(path, 'rev-parse', '--verify', 'HEAD^{commit}').decode('ascii')
    except Exception:
        shutil.rmtree(path, ignore_errors=True)
        raise


def _strict_json(data):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError('duplicate JSON key')
            out[key] = value
        return out

    try:
        return json.loads(
            data.decode('utf-8'),
            object_pairs_hook=pairs,
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError('invalid JSON')),
        )
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('invalid JSON') from exc


def read_copy(path, base_commit) -> dict:
    path = Path(path)
    if not isinstance(base_commit, str) or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', base_commit):
        raise ValueError('invalid base commit')
    head = _git(path, 'rev-parse', '--verify', 'HEAD^{commit}').decode('ascii')
    try:
        _git(path, 'merge-base', '--is-ancestor', base_commit, head)
    except ValueError as exc:
        raise ValueError('base is not an ancestor') from exc
    if _git(path, 'status', '--porcelain=v1', '--untracked-files=all'):
        raise ValueError('working copy is not clean')
    tree = _git(path, 'ls-tree', '-r', '-z', '--full-tree', head)
    state = {'devices': [], 'locations': []}
    seen = set()
    for entry in tree.split(b'\0'):
        if not entry:
            continue
        meta, name = entry.split(b'\t', 1)
        mode, objtype, oid = meta.split()
        parts = name.split(b'/')
        if (
            len(parts) != 2
            or parts[0] not in (b'devices', b'locations')
            or mode != b'100644'
            or objtype != b'blob'
        ):
            raise ValueError('unexpected inventory tree')
        kind = parts[0].decode()
        try:
            ident = int(parts[1][:-5]) if parts[1].endswith(b'.json') else 0
        except ValueError:
            ident = 0
        if ident <= 0 or parts[1] != f'{ident}.json'.encode() or (kind, ident) in seen:
            raise ValueError('invalid inventory path')
        seen.add((kind, ident))
        row = _strict_json(_git(path, 'cat-file', 'blob', oid.decode()))
        if not isinstance(row, dict) or row.get('id') != ident:
            raise ValueError('record ID differs from Git path')
        state[kind].append(row)
    return validate_state(state)
