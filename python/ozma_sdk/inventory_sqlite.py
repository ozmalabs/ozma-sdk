# SPDX-License-Identifier: MIT
"""SQLite working-copy export for the device inventory pilot."""

import sqlite3
from contextlib import closing
from pathlib import Path

from .inventory_store import validate_state

_DDL = {
    'devices': 'CREATE TABLE devices(id INTEGER PRIMARY KEY, name TEXT NOT NULL, location_id INTEGER NOT NULL, "limit" INTEGER NOT NULL)',
    'locations': 'CREATE TABLE locations(id INTEGER PRIMARY KEY, name TEXT NOT NULL)',
}


def export_copy(path: Path, state: dict) -> None:
    state = validate_state(state)
    path = Path(path)
    path.touch(mode=0o600, exist_ok=False)
    try:
        with closing(sqlite3.connect(path)) as db, db:
            for sql in _DDL.values():
                db.execute(sql)
            db.executemany('INSERT INTO devices VALUES (:id,:name,:location_id,:limit)', state['devices'])
            db.executemany('INSERT INTO locations VALUES (:id,:name)', state['locations'])
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def read_copy(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected regular SQLite working copy')
    try:
        with closing(sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('BEGIN')
            objects = db.execute('SELECT type,name,sql FROM sqlite_schema ORDER BY name').fetchall()
            if objects != [('table', name, sql) for name, sql in _DDL.items()]:
                raise ValueError('unexpected SQLite schema')
            db.row_factory = sqlite3.Row
            return validate_state(
                {
                    name: [dict(row) for row in db.execute(f'SELECT * FROM {name} ORDER BY id')]
                    for name in _DDL
                }
            )
    except sqlite3.Error as exc:
        raise ValueError('invalid SQLite working copy') from exc
