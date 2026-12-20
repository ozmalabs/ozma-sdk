# SPDX-License-Identifier: MIT
"""Bounded, read-only Git and SQLite projections of arbitrary OzmaFS files."""

import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from .ozmafs import PinnedFile, namespace


def _snapshot(entries):
    files = namespace(entries)
    if len(files) > 4096 or sum(f.size for f in files.values()) > 64 * 1024**2:
        raise ValueError('projection exceeds snapshot budget')
    for name, item in sorted(files.items()):
        yield name, item, item.read(0, item.size)


def _image(body):
    return PinnedFile.from_bytes('sha256:' + hashlib.sha256(body).hexdigest(), body)


def sqlite_file(entries):
    """Build a standalone SQLite database containing paths, local points and exact bytes."""
    db = sqlite3.connect(':memory:')
    try:
        with db:
            db.execute('CREATE TABLE files(path TEXT PRIMARY KEY NOT NULL, point TEXT NOT NULL, body BLOB NOT NULL)')
            db.executemany('INSERT INTO files VALUES (?,?,?)',
                           ((name, item.point, body) for name, item, body in _snapshot(entries)))
        return _image(db.serialize())
    finally:
        db.close()


def git_repository(entries):
    """Return relative bare-repository entries with one synthetic snapshot commit."""
    # Use Git plumbing to preserve byte content without interpreting attributes or filters.
    message = b'OzmaFS snapshot'
    stream = bytearray(b'commit refs/heads/main\ncommitter OzmaFS <snapshot@ozma.invalid> 0 +0000\n'
                       b'data %d\n' % len(message) + message + b'\n')
    for name, _, body in _snapshot(entries):
        if any(part.lower() == '.git' for part in name.split('/')):
            raise ValueError('reserved Git path')
        quoted = name.encode().replace(b'\\', b'\\\\').replace(b'"', b'\\"').replace(b'\n', b'\\n')
        stream.extend(b'M 100644 inline "' + quoted + b'"\ndata %d\n' % len(body))
        stream.extend(body)
        stream.extend(b'\n')
    stream.extend(b'\ndone\n')
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        def git(*args, data=b''):
            subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=root,
                           env=env, input=data, capture_output=True, check=True, timeout=60)

        git('init', '--bare', '--template=', '--object-format=sha1', '-b', 'main')
        git('fast-import', '--quiet', '--done', data=stream)
        git('fsck', '--full', '--strict')
        return [(path.relative_to(root).as_posix(), _image(path.read_bytes()))
                for path in sorted(root.rglob('*')) if path.is_file()]
