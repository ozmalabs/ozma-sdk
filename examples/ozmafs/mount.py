#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compose independent OzmaFS providers without a source checkout or graph."""

import argparse
import sqlite3

from ozma_sdk.ozmafs import PinnedFile
from ozma_sdk.ozmafs_fuse import mount_readonly
from ozma_sdk.ozmafs_views import git_repository, sqlite_file


def entries(db):
    # A private SQLite read transaction pins the rows for this mount.
    for row, size in db.execute('SELECT id, length(body) FROM items'):
        def read_at(offset, count, key=row):
            result = db.execute('SELECT substr(body, ?, ?) FROM items WHERE id=?',
                                (offset + 1, count, key)).fetchone()
            if result is None:
                raise OSError('snapshot no longer available')
            return result[0]

        yield f'items/{row}.txt', PinnedFile(f'demo-db:1:{row}', size, read_at)

    # A virtual file can answer reads without materializing its entire body.
    yield 'computed/ramp.bin', PinnedFile('ramp:1', 1024 * 1024,
        lambda start, count: bytes(i % 256 for i in range(start, start + count)))
    yield 'README.txt', PinnedFile.from_bytes('readme:1', b'OzmaFS provider demo\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mountpoint')
    parser.add_argument('--views', action='store_true', help='also expose Git and SQLite snapshots')
    args = parser.parse_args()
    db = sqlite3.connect(':memory:')
    try:
        db.execute('CREATE TABLE items (id INTEGER PRIMARY KEY, body BLOB NOT NULL)')
        db.executemany('INSERT INTO items VALUES (?, ?)', [(1, b'alpha\n'), (2, b'beta\n')])
        db.commit()
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        files = list(entries(db))
        if args.views:
            repo = git_repository(files)
            database = sqlite_file(files)
            files.append(('snapshot.sqlite', database))
            files.extend(('snapshot.git/' + name, item) for name, item in repo)
        mount_readonly(args.mountpoint, files)
    finally:
        db.close()
