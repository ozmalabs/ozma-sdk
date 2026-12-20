# SPDX-License-Identifier: MIT
"""Private working-copy codecs for immutable object buckets."""

import hashlib
import os
import sqlite3
import subprocess
from pathlib import PurePosixPath

from .ozmafs_sessions import View


def _files(state):
    if not isinstance(state, dict) or any(
        not isinstance(k, str) or not isinstance(v, bytes) for k, v in state.items()
    ):
        raise ValueError('object state must map paths to bytes')
    result = {}
    for name, body in state.items():
        p = PurePosixPath(name)
        if (
            p.is_absolute()
            or not name
            or any(x in ('', '.', '..', '.git') for x in name.split('/'))
            or '\\' in name
        ):
            raise ValueError('unsafe object path')
        result[name] = body
    return result


def _export_files(path, state):
    files = _files(state)
    path.mkdir()
    for name, body in files.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    return {'paths': sorted(files)}


def _read_files(path, base, metadata):
    expected = _files(base)
    if not isinstance(metadata, dict) or metadata.get('paths') != sorted(expected):
        raise ValueError('invalid object metadata')
    actual = {}
    for name in expected:
        target = path / name
        cursor = path
        for part in name.split('/'):
            cursor = cursor / part
            if cursor.is_symlink():
                raise ValueError('symlinks are not allowed')
        if not target.is_file():
            raise ValueError('object membership changed')
        actual[name] = target.read_bytes()
    found = {p.relative_to(path).as_posix() for p in path.rglob('*') if p.is_file() or p.is_symlink()}
    if found != set(expected):
        raise ValueError('object membership changed')
    return actual


def _export_sqlite(path, state):
    files = _files(state)
    db = sqlite3.connect(path)
    try:
        db.execute(
            'CREATE TABLE files(path TEXT PRIMARY KEY NOT NULL, point TEXT NOT NULL, body BLOB NOT NULL)'
        )
        db.executemany(
            'INSERT INTO files VALUES (?,?,?)',
            ((n, hashlib.sha256(b).hexdigest(), b) for n, b in files.items()),
        )
        db.commit()
    finally:
        db.close()
    return {'paths': sorted(files)}


def _read_sqlite(path, base, metadata):
    expected = _files(base)
    if (
        path.is_symlink()
        or not path.is_file()
        or not isinstance(metadata, dict)
        or metadata.get('paths') != sorted(expected)
    ):
        raise ValueError('invalid object database')
    db = sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True)
    try:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        if db.execute('SELECT name FROM sqlite_schema WHERE sql IS NOT NULL').fetchall() != [('files',)]:
            raise ValueError('unexpected schema objects')
        if db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='files'").fetchone() != (
            'CREATE TABLE files(path TEXT PRIMARY KEY NOT NULL, point TEXT NOT NULL, body BLOB NOT NULL)',
        ):
            raise ValueError('invalid object database schema')
        rows = db.execute('SELECT path,point,body FROM files').fetchall()
    except sqlite3.DatabaseError as exc:
        raise ValueError('invalid object database') from exc
    finally:
        db.close()
    result = {}
    for name, point, body in rows:
        if (
            name not in expected
            or not isinstance(body, bytes)
            or point != hashlib.sha256(expected[name]).hexdigest()
        ):
            raise ValueError('invalid object database row')
        result[name] = body
    if result.keys() != expected.keys():
        raise ValueError('object membership changed')
    return result


def _git_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(
        GIT_CONFIG_NOSYSTEM='1',
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_AUTHOR_NAME='Ozma',
        GIT_AUTHOR_EMAIL='ozma@invalid',
        GIT_COMMITTER_NAME='Ozma',
        GIT_COMMITTER_EMAIL='ozma@invalid',
        GIT_AUTHOR_DATE='@0 +0000',
        GIT_COMMITTER_DATE='@0 +0000',
    )
    env.update(GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='')
    return env


def _git(path, *args, input=None):
    return subprocess.run(
        ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false', *args],
        cwd=path,
        env=_git_env(),
        input=input,
        capture_output=True,
        timeout=30,
        check=True,
    ).stdout


def _export_git(path, state):
    files = _files(state)
    path.mkdir()
    _git(path, 'init', '--quiet', '--template=', '-b', 'main')
    index = bytearray()
    for name, body in sorted(files.items()):
        blob = _git(path, 'hash-object', '-w', '--stdin', input=body).strip().decode()
        index.extend(f'100644 {blob}\t{name}\0'.encode())
    _git(path, 'update-index', '-z', '--index-info', input=index)
    tree_id = _git(path, 'write-tree').strip().decode()
    commit = _git(path, 'commit-tree', tree_id, input=b'Initial object snapshot\n').strip().decode()
    _git(path, 'update-ref', 'refs/heads/main', commit)
    _git(path, 'symbolic-ref', 'HEAD', 'refs/heads/main')
    _git(path, 'checkout-index', '-a', '-f')
    return {'paths': sorted(files), 'commit': commit}


def _read_git(path, base, metadata):
    expected = _files(base)
    if (
        path.is_symlink()
        or not path.is_dir()
        or not isinstance(metadata, dict)
        or metadata.get('paths') != sorted(expected)
    ):
        raise ValueError('invalid object repository')
    try:
        head = _git(path, 'rev-parse', '--verify', 'HEAD^{commit}').strip().decode()
        initial = metadata['commit']
        _git(path, 'merge-base', '--is-ancestor', initial, head)
        names = set()
        for entry in _git(path, 'ls-tree', '-r', '-z', head).split(b'\0'):
            if entry:
                if not entry.startswith(b'100644 blob '):
                    raise ValueError('expected regular Git blobs')
                names.add(entry.split(b'\t', 1)[1].decode())
        if names != set(expected) or _git(path, 'status', '--porcelain', '-z', '--untracked-files=all'):
            raise ValueError('object membership changed or uncommitted changes')
        result = {}
        for name in expected:
            body = _git(path, 'show', f'{head}:{name}')
            result[name] = body
        return result
    except (subprocess.CalledProcessError, KeyError, UnicodeError) as exc:
        raise ValueError('invalid object repository') from exc


def views():
    return {
        'files': View('files', _export_files, _read_files),
        'git': View('git', _export_git, _read_git),
        'sqlite': View('objects.sqlite', _export_sqlite, _read_sqlite),
    }
