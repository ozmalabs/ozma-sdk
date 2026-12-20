# SPDX-License-Identifier: MIT
"""Local OzmaFS/DS inventory pilot: independent working copies and explicit publication."""

import argparse
import hashlib
import json
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from . import change_ir, inventory_git, inventory_sqlite
from . import inventory_store as store
from .ozmafs import PinnedFile
from .ozmafs_sessions import Sessions, View
from .ozmafs_views import git_repository


def _bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + '\n').encode()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON key')
    return obj


def _load(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024**2:
        raise ValueError('expected a small regular JSON file')
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique)


def _files(state):
    return {f'{table}/{row["id"]}.json': row for table in ('devices', 'locations') for row in state[table]}


def _read_files(directory, base):
    expected = _files(base)
    if directory.is_symlink() or {p.name for p in directory.iterdir()} != set(base):
        raise ValueError('unexpected inventory directory')
    edited = {}
    for table in base:
        folder = directory / table
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError('expected a collection directory')
        if {f'{table}/{p.name}' for p in folder.iterdir()} != {
            p for p in expected if p.startswith(table + '/')
        }:
            raise ValueError('inventory membership changed')
        edited[table] = [_load(folder / f'{row["id"]}.json') for row in base[table]]
        if any(
            not isinstance(row, dict) or row.get('id') != original['id']
            for row, original in zip(edited[table], base[table])
        ):
            raise ValueError('record ID differs from path')
    return edited


def _export_files(directory, state):
    for table in state:
        (directory / table).mkdir(parents=True)
    for path, row in _files(state).items():
        (directory / path).write_bytes(_bytes(row))
    return {}


def _export_database(path, state):
    inventory_sqlite.export_copy(path, state)
    return {'sqliteBaseSha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def history(root):
    return change_ir.from_inventory(store.history(root / 'authority.db'), scope=(root / 'scope').read_text())


def _pinned_files(point, state):
    return [(name, PinnedFile.from_bytes(point, _bytes(row))) for name, row in _files(state).items()]


def _pinned_database(point, state):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / 'inventory.sqlite'
        inventory_sqlite.export_copy(db, state)
        database = PinnedFile.from_bytes(point, db.read_bytes())
    return [('inventory.sqlite', database)]


def _pinned_git(point, state):
    return [('inventory.git/' + name, item) for name, item in git_repository(_pinned_files(point, state))]


sessions = Sessions(
    'inventory/1',
    store.STORE,
    {
        'files': View(
            'files',
            _export_files,
            lambda path, base, meta: _read_files(path, base),
            _pinned_files,
            lambda old: {},
        ),
        'sqlite': View(
            'inventory.sqlite',
            _export_database,
            lambda path, base, meta: inventory_sqlite.read_copy(path),
            _pinned_database,
            lambda old: {},
        ),
        'git': View(
            'git',
            lambda path, state: {'gitBase': inventory_git.export_copy(path, state)},
            lambda path, base, meta: inventory_git.read_copy(path, meta.get('gitBase')),
            _pinned_git,
            lambda old: {'gitBase': old.get('gitBase')},
        ),
    },
    editable=('devices.name', 'devices.limit', 'devices.location_id'),
)

init = sessions.init
checkout = sessions.checkout
collect = sessions.collect
candidate = sessions.candidate
pinned_views = sessions.pinned_views


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init').add_argument('private_json', type=Path)
    commands.add_parser('checkout').add_argument('session')
    for action in ('diff', 'preview', 'publish'):
        operation = commands.add_parser(action)
        operation.add_argument('views', nargs='+')
        if action == 'publish':
            operation.add_argument('--expected')
    commands.add_parser('history')
    mount = commands.add_parser('mount')
    mount.add_argument('directory', type=Path)
    mount.add_argument('--generation', type=int)
    args = parser.parse_args()
    root = args.root
    try:
        if args.command == 'init':
            init(root, _load(args.private_json))
        elif args.command == 'checkout':
            print(checkout(root, args.session))
        elif args.command == 'history':
            print(json.dumps(history(root), indent=2))
        elif args.command == 'mount':
            from .ozmafs_fuse import mount_readonly

            mount_readonly(args.directory, pinned_views(root, args.generation))
        elif args.command == 'diff':
            print(json.dumps(collect(root, args.views), indent=2))
        else:
            print(
                json.dumps(
                    candidate(
                        root,
                        args.views,
                        publish=args.command == 'publish',
                        expected=getattr(args, 'expected', None),
                    ),
                    indent=2,
                )
            )
    except (ValueError, OSError, sqlite3.Error, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
