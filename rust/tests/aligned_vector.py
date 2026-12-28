# SPDX-License-Identifier: MIT
"""Synthetic interoperability and refusal fixtures for the Rust aligned reader."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from contextlib import closing

from ozma_sdk import Package
from ozma_sdk.ozmapack_disk import HEADER, SLOT, SPAN

root = Path(sys.argv[1])
layouts = ('stream', 'paged', 'grouped')
points = []
live = root / 'live'

with Package.create(live, package_id='aligned-vector', alignment=4096) as pack:
    for g in range(3):
        with pack.workspace(expected=pack.head) as w:
            if g == 0:
                for j, key in enumerate(layouts):
                    w.put(key, bytes((i + 17*j) % 251 for i in range(65553)), layout=key)
                w.put('empty', b'')
                w.put('paged', b'preview', rep='alt')
                w.put('gone', b'old')
            else:
                for key in layouts:
                    w.patch(key, (4096 if g == 1 else 65536) - 1, b'XY',
                            expected=pack.resolve(key).revision)
                if g == 1:
                    w.retire('gone')
                else:
                    w.put('gone', b'new')
        revisions = {k: pack.resolve(k).revision for k in (*layouts, 'empty')}
        revisions['alt'] = pack.resolve('paged', 'alt').revision
        if g != 1:
            revisions['gone'] = pack.resolve('gone').revision
        points.append(dict(head=pack.head, rev=revisions))
        if g == 1:
            (root / 'even').write_bytes(live.read_bytes())
    pack.verify(expected=pack.head)
    for alignment in (4096, 65536, 131072):
        pack.snapshot(root / str(alignment), alignment=alignment, max_file_bytes=8 << 20)
    pack.standalone(root / 'compact')
    leaf = pack.resolve('paged', 'alt').root
    branch = pack.resolve('stream').root

def digest(data):
    return hashlib.sha256(data).digest()

# Place a valid leaf in the second 64 KiB of a 128 KiB allocation. This
# models the geometry of a shared run without requiring filesystem cloning.
catalog = root / 'scratch.sqlite'
wide = bytearray((root / '131072').read_bytes())
wide_header = list(HEADER.unpack_from(wide))
catalog.write_bytes(wide[wide_header[4]:])
with closing(sqlite3.connect(catalog)) as db, db:
    desc, = db.execute('SELECT data FROM blocks WHERE hash=?', (leaf,)).fetchone()
    pos, size = SPAN.unpack(desc)
    assert pos % 131072 == 0 and pos + 65536 + size <= wide_header[4]
    wide[pos+65536:pos+65536+size] = wide[pos:pos+size]
    db.execute('UPDATE blocks SET data=? WHERE hash=?', (SPAN.pack(pos+65536, size), leaf))
wide[wide_header[4]:] = catalog.read_bytes()
assert len(wide) == wide_header[6]
wide_header[-1] = digest(wide[wide_header[4]:])
header = HEADER.pack(*wide_header)
wide[:HEADER.size+32] = header + digest(header)
(root / 'interior').write_bytes(wide)
with Package.open(root / 'interior') as check:
    check.verify(expected=points[-1]['head'])

# Derive negative cases from an actual single-publication snapshot. Recompute
# outer digests so the specified check, not a stale checksum, decides each case.
original = (root / '4096').read_bytes()
fields = list(HEADER.unpack_from(original))
start, length = fields[4:6]
assert fields[3] == 0 and fields[6] == len(original)
for case in ('version', 'application', 'view', 'extra', 'package', 'head',
             'short', 'text', 'reserved', 'unaligned', 'long', 'cross', 'overflow',
             'branch', 'wrong_leaf', 'wrong_revision', 'wrong_binding'):
    catalog.write_bytes(original[start:])
    with closing(sqlite3.connect(catalog)) as db, db:
        changes = {
            'version': 'PRAGMA user_version=1',
            'application': 'PRAGMA application_id=0',
            'view': 'CREATE VIEW active AS SELECT * FROM blocks',
            'extra': 'CREATE TABLE extra(x)',
            'package': "INSERT INTO package VALUES('second')",
            'head': "UPDATE generations SET hash='bad' WHERE seq=(SELECT max(seq) FROM generations)",
            'wrong_revision': "UPDATE revisions SET size=size+1 WHERE resource='paged' AND rep='alt'",
            'wrong_binding': "UPDATE changes SET revision=(SELECT hash FROM revisions WHERE resource='empty') WHERE resource='paged' AND rep='alt'",
        }
        if case in changes:
            db.execute(changes[case])
        else:
            desc, = db.execute('SELECT data FROM blocks WHERE hash=?', (leaf,)).fetchone()
            pos, size = SPAN.unpack(desc)
            replacements = {
                'short': desc[:-1], 'text': 'x'*12, 'reserved': SPAN.pack(SLOT, size),
                'unaligned': SPAN.pack(pos+1, size), 'long': SPAN.pack(pos, 65537),
                'cross': SPAN.pack(start, 1), 'overflow': SPAN.pack(2**64-4096, 4096),
                'branch': SPAN.pack(start, 1), 'wrong_leaf': SPAN.pack(pos, size-1),
            }
            db.execute('UPDATE blocks SET data=? WHERE hash=?',
                       (replacements[case], branch if case == 'branch' else leaf))
    blob = catalog.read_bytes()
    changed = fields.copy()
    changed[5:7] = [len(blob), start+len(blob)]
    changed[-1] = digest(blob)
    header = HEADER.pack(*changed)
    (root / case).write_bytes(header + digest(header) + original[HEADER.size+32:start] + blob)
catalog.unlink()
with Package.open(root / '4096') as check:
    pos, size = check.volume.span(check.db.execute('SELECT data FROM blocks WHERE hash=?', (leaf,)).fetchone()[0])
bad = bytearray(original)
bad[pos+size-1] ^= 1
(root / 'corrupt_leaf').write_bytes(bad)
print(json.dumps(dict(points=points, limit=length)))
