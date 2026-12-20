# SPDX-License-Identifier: MIT
import json
import sqlite3
import struct
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ozma_sdk.ozma_delta import change_ir
from ozma_sdk.ozma_delta import change_ir_wal as wal
from ozma_sdk.ozma_delta import change_ir_zfs as zfs


def empty_increment(order):
    # Synthetic no-op incremental substream, with a legacy zero per-record checksum.
    header = struct.pack(order + 'IIQQQIIQQ256s', 0, 0, 0x2F5BACBAC, 1, 123, 2, 4, 20, 10, b'pool/home@b')
    sums = [0] * 4
    for word in struct.unpack(order + '78I', header):
        sums[0] += word
        for n in range(1, 4):
            sums[n] += sums[n - 1]
    return header + struct.pack(order + 'II5Q264x', 5, 0, *sums, 20)


class Streams(unittest.TestCase):
    def test_zfs(self):
        for order in ('<', '>'):
            raw = empty_increment(order)
            doc = json.loads(json.dumps(zfs.capture(raw, scope='test:pool')))
            self.assertEqual(zfs.read_stream(doc, expected_base='000000000000000a'), raw)
            self.assertEqual(zfs.pinned_file(doc).read(300, 40), raw[300:340])
            with self.assertRaises(ValueError):
                zfs.read_stream(doc, expected_base='000000000000000b')
            doc['native']['toGuid'] = '0' * 16
            with self.assertRaises(ValueError):
                change_ir.validate(doc)
            for bad in (
                raw[:-1],
                raw + raw,
                raw[:48] + bytes(8) + raw[56:],
                raw[:320] + bytes(32) + raw[352:],
            ):
                with self.assertRaises(ValueError):
                    zfs.capture(bad, scope='test:pool')

    def test_sqlite_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'main.db'
            with closing(sqlite3.connect(path, isolation_level=None)) as db:
                db.execute('PRAGMA page_size=1024')
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('PRAGMA wal_autocheckpoint=0')
                db.execute('CREATE TABLE x(v BLOB)')
                db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                base = path.read_bytes()
                db.execute('INSERT INTO x VALUES(zeroblob(4096))')
                first = Path(str(path) + '-wal').read_bytes()
                db.execute('INSERT INTO x VALUES(zeroblob(8192))')
                raw = Path(str(path) + '-wal').read_bytes()
                db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                final = path.read_bytes()
            doc = json.loads(json.dumps(wal.capture(raw, base=base, scope='test:db'), sort_keys=True))
            self.assertEqual(wal.read_stream(doc), raw)
            self.assertEqual(wal.pinned_file(doc).read(0, 32), raw[:32])
            self.assertEqual(len(doc['changes']), 2)
            initial = wal.capture(first, base=base, scope='test:db')
            self.assertEqual(doc['changes'][next(iter(initial['changes']))]['parents'], [])
            frame = initial['native']['lastCommitFrame']
            for count, stop in [(1, frame), (2, None)]:
                image = wal.materialize(doc, base=base, commit_frame=stop)
                if count == 2:
                    self.assertEqual(image, final)
                out = Path(tmp) / f'{count}.db'
                out.write_bytes(image)
                with closing(sqlite3.connect(out.as_uri() + '?immutable=1', uri=True)) as db:
                    self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                    self.assertEqual(db.execute('SELECT count(*) FROM x').fetchone(), (count,))
            tail = wal.capture(raw[: len(first) + 1048], base=base, scope='test:db')
            self.assertEqual(tail['native']['lastCommitFrame'], frame)
            self.assertEqual(wal.materialize(tail, base=base), wal.materialize(initial, base=base))
            with self.assertRaises(ValueError):
                wal.materialize(doc, base=final)
            with self.assertRaises(ValueError):
                wal.materialize(doc, base=base, commit_frame=1)
            for bad in (raw[:-1], raw[:40] + bytes(8) + raw[48:], raw[:60] + bytes([raw[60] ^ 1]) + raw[61:]):
                with self.assertRaises(ValueError):
                    wal.capture(bad, base=base, scope='test:db')
            doc['native']['lastCommitFrame'] = frame
            with self.assertRaises(ValueError):
                change_ir.validate(doc)
