# SPDX-License-Identifier: MIT
"""OzmaPack v1. Immutable resource revisions in a portable SQLite application file."""

import hashlib
import io
import json
import os
import sqlite3
import struct
import tempfile
import uuid
from contextlib import closing, contextmanager
from pathlib import Path, PurePosixPath

from .ozmafs import PinnedFile, namespace

MAGIC = 0x4F5A504B
CHUNK = 65536
FANOUT = 64
DDL = """
CREATE TABLE package(id TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE blocks(hash TEXT PRIMARY KEY, data BLOB NOT NULL) WITHOUT ROWID;
CREATE TABLE revisions(hash TEXT PRIMARY KEY, resource TEXT NOT NULL, rep TEXT NOT NULL,
 kind TEXT NOT NULL, metadata TEXT NOT NULL, root TEXT NOT NULL, size INTEGER NOT NULL, height INTEGER NOT NULL) WITHOUT ROWID;
CREATE TABLE generations(seq INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL, parent TEXT);
CREATE TABLE changes(seq INTEGER NOT NULL, position INTEGER NOT NULL, hash TEXT UNIQUE NOT NULL,
 resource TEXT NOT NULL, rep TEXT NOT NULL, prior TEXT, revision TEXT, previous TEXT, evidence TEXT NOT NULL,
 PRIMARY KEY(seq,position), UNIQUE(resource,rep,seq)) WITHOUT ROWID;
CREATE TABLE relations(revision TEXT PRIMARY KEY,subject TEXT NOT NULL,predicate TEXT NOT NULL,object TEXT NOT NULL) WITHOUT ROWID;
CREATE INDEX outgoing ON relations(subject,predicate);
CREATE INDEX incoming ON relations(object,predicate);
"""


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))


def _hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _require(condition, message='invalid OzmaPack'):
    if not condition:
        raise ValueError(message)


def _id(value):
    _require(
        type(value) is str and value.strip() and '\x00' not in value and len(value.encode()) <= 4096,
        'invalid identifier',
    )
    return value


def _object(text):
    _require(type(text) is str and len(text.encode()) <= 1048576, 'oversize metadata')
    result = json.loads(text)
    _require(type(result) is dict and _json(result) == text, 'invalid metadata')
    return result


def _path(path):
    _id(path)
    _require(
        not set(path.split('/')) & {'', '.', '..', '.git', '.ozagia'}
        and '\\' not in path
        and ':' not in path
        and not PurePosixPath(path).is_absolute(),
        'unsafe projection path',
    )
    return path


def _leaf(data):
    return hashlib.sha256(b'\0' + data).hexdigest()


class Resource:
    def __init__(self, pack, revision):
        self.pack = pack
        row = pack.db.execute(
            'SELECT resource,rep,kind,metadata,root,size,height FROM revisions WHERE hash=?', (revision,)
        ).fetchone()
        _require(row and _hash(['revision', *row]) == revision, 'invalid revision')
        self.resource_id, self.representation_id, self.kind, text, self.root, self.size, self.height = row
        for name in row[:3]:
            _id(name)
        _require(
            type(self.height) is int and 0 <= self.height <= 16 and type(self.size) is int and self.size >= 0
        )
        self.revision = revision
        self.metadata = _object(text)
        if 'path' in self.metadata:
            _path(self.metadata['path'])

    def _parts(self, key, size, height, offset, count):
        item = self.pack._block(key, size, height)
        if not height:
            yield item[offset : offset + count]
            return
        for child, n in item:
            if offset < n and count:
                take = min(count, n - offset)
                yield from self._parts(child, n, height - 1, offset, take)
                count -= take
            offset = max(0, offset - n)
            if not count:
                break

    def read(self, offset, length):
        _require(
            type(offset) is int and offset >= 0 and type(length) is int and 0 <= length <= 8 * 1024**2,
            'invalid aperture',
        )
        length = min(length, max(0, self.size - offset))
        data = b''.join(self._parts(self.root, self.size, self.height, offset, length))
        _require(len(data) == length, 'incomplete range')
        return data

    def pinned(self):
        return PinnedFile(self.revision, self.size, self.read)

    def open(self):
        return self.pinned().open()

    def history(self):
        return self.pack.history(self.resource_id, self.representation_id)

    def element(self, *indices):
        """Read a row-major fixed-width typed array element without decoding adjacent values."""
        shape = self.metadata['shape']
        fmt = self.metadata['dtype']
        _require(
            fmt in ('<d', '<f', '<q', '<i', '<H', '<B')
            and type(shape) is list
            and len(shape) == len(indices) <= 32
        )
        width = struct.calcsize(fmt)
        size = width
        pos = 0
        for dim, i in zip(shape, indices):
            _require(type(dim) is int and type(i) is int and 0 <= i < dim <= self.size)
            size *= dim
            pos = pos * dim + i
        _require(size == self.size, 'invalid array shape')
        return struct.unpack(fmt, self.read(pos * width, width))[0]

    def page(self, section, offset=0, limit=16, budget=65536, *, at=None):
        """Read a persisted Ocelot section index without parsing the rest of the seed."""
        _require(
            type(offset) is int
            and offset >= 0
            and type(limit) is int
            and 1 <= limit <= 256
            and type(budget) is int
            and 0 < budget <= 8388608
        )
        index = self.pack.resolve(self.resource_id, 'index:' + self.representation_id + ':' + section, at=at)
        _require(
            index.kind == 'org.ozma.ocelot.ranges/1'
            and index.metadata.get('source') == self.revision
            and index.size % 16 == 0,
            'stale section index',
        )
        count = index.size // 16
        rows = []
        for i in range(offset, min(count, offset + limit)):
            a, n = struct.unpack('<QQ', index.read(i * 16, 16))
            _require(a + n <= self.size, 'invalid indexed span')
            if n > budget:
                if not rows:
                    rows.append({'index': i, 'offset': a, 'bytes': n, 'omitted': True})
                break
            rows.append({'index': i, 'offset': a, 'bytes': n, 'item': json.loads(self.read(a, n))})
            budget -= n
        end = offset + len(rows)
        return {
            'revision': self.revision,
            'section': section,
            'count': count,
            'items': rows,
            'next': end if end < count else None,
        }


class Package:
    def __init__(self, path, *, writable=False):
        self.path = Path(path).resolve(strict=True)
        self.writable = writable
        self.db = sqlite3.connect(
            self.path.as_uri() + ('?mode=rw' if writable else '?mode=ro'),
            uri=True,
            isolation_level=None,
            timeout=10,
        )
        try:
            db = self.db
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA cache_size=-4096')
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 3 * 1024**2)
            _require(
                db.execute('PRAGMA application_id').fetchone() == (MAGIC,)
                and db.execute('PRAGMA user_version').fetchone() == (1,),
                'unsupported OzmaPack',
            )
            _require(
                db.execute(
                    "SELECT count(*) FROM sqlite_schema WHERE type IN ('trigger','view') OR sql LIKE 'CREATE VIRTUAL%'"
                ).fetchone()
                == (0,),
                'unexpected active schema',
            )
            _require(
                {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
                == {'package', 'blocks', 'revisions', 'changes', 'generations', 'relations'},
                'unexpected package tables',
            )
            if writable:
                _require(
                    db.execute('PRAGMA journal_mode').fetchone() == ('delete',), 'unexpected journal mode'
                )
                db.execute('PRAGMA synchronous=FULL')
            ids = db.execute('SELECT id FROM package LIMIT 2').fetchall()
            _require(len(ids) == 1)
            self.id = _id(ids[0][0])
            self.head
        except BaseException:
            self.close()
            raise

    @classmethod
    def create(cls, path, *, package_id=None):
        name = _id(str(uuid.uuid4()) if package_id is None else package_id)
        path = Path(path)
        with path.open('xb'):
            pass
        try:
            with closing(sqlite3.connect(path)) as db, db:
                db.executescript(f'PRAGMA application_id={MAGIC}; PRAGMA user_version=1;' + DDL)
                db.execute('INSERT INTO package VALUES(?)', (name,))
                db.execute(
                    'INSERT INTO generations VALUES(0,?,NULL)', (_hash(['generation', name, 0, None, []]),)
                )
            return cls(path, writable=True)
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    @classmethod
    def open(cls, path, *, writable=False):
        return cls(path, writable=writable)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    @property
    def head(self):
        row = self.db.execute('SELECT hash FROM generations ORDER BY seq DESC LIMIT 1').fetchone()
        _require(row, 'no committed generation')
        return row[0]

    def _seq(self, point):
        row = self.db.execute(
            'SELECT seq FROM generations WHERE hash=?', (self.head if point is None else point,)
        ).fetchone()
        _require(row, 'unknown generation')
        return row[0]

    def _latest(self, key, rep, seq):
        row = self.db.execute(
            'SELECT revision,hash FROM changes WHERE resource=? AND rep=? AND seq<=? ORDER BY seq DESC LIMIT 1',
            (_id(key), _id(rep), seq),
        ).fetchone()
        return row or (None, None)

    def resolve(self, key, rep='native', *, at=None):
        revision, _ = self._latest(key, rep, self._seq(at))
        if revision is None:
            raise KeyError((key, rep))
        value = Resource(self, revision)
        _require((value.resource_id, value.representation_id) == (key, rep), 'binding mismatch')
        return value

    def resources(self, *, at=None):
        seq = self._seq(at)
        for key, rep, revision in self.db.execute(
            """SELECT resource,rep,revision FROM changes c WHERE seq<=? AND revision IS NOT NULL
          AND NOT EXISTS(SELECT 1 FROM changes d WHERE d.resource=c.resource AND d.rep=c.rep AND d.seq>c.seq AND d.seq<=?) ORDER BY resource,rep""",
            (seq, seq),
        ):
            value = Resource(self, revision)
            _require((value.resource_id, value.representation_id) == (key, rep))
            yield value

    def history(self, key, rep='native'):
        for row in self.db.execute(
            """SELECT g.hash,c.hash,c.prior,c.revision,c.previous,c.evidence FROM changes c JOIN generations g USING(seq)
          WHERE resource=? AND rep=? ORDER BY seq DESC""",
            (key, rep),
        ):
            yield dict(
                zip(
                    ('generation', 'change', 'prior', 'revision', 'previous', 'evidence'),
                    (*row[:5], _object(row[5])),
                )
            )

    def files(self, *, at=None):
        return namespace(
            (r.metadata['path'], r.pinned()) for r in self.resources(at=at) if 'path' in r.metadata
        )

    def relationships(self, key, *, incoming=False, at=None):
        seq = self._seq(at)
        side = 'object' if incoming else 'subject'
        for revision, resource, rep in self.db.execute(
            f"""SELECT e.revision,r.resource,r.rep FROM relations e
            JOIN revisions r ON r.hash=e.revision WHERE e.{side}=? ORDER BY e.predicate,e.revision""",
            (_id(key),),
        ):
            if self._latest(resource, rep, seq)[0] == revision:
                value = Resource(self, revision)
                _require(value.metadata[side] == key)
                yield value

    def restore_ledger(self, ledger, *, at=None):
        """Import a complete selected Delta stream atomically, without executing it."""
        from .delta_ledger import Ledger

        point = self.head if at is None else at
        self.verify()
        with closing(sqlite3.connect(ledger.path, timeout=30)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            count = 0
            for r in self.resources(at=point):
                if r.kind != 'org.ozma.delta.event/1':
                    continue
                event = json.loads(r.read(0, r.size))
                actual = Ledger._insert(db, event['scope'], event['kind'], event['ref'], event['parents'])
                _require(actual == event['point'], 'Delta identity mismatch')
                count += 1
            return count

    def _block(self, key, size, height):
        row = self.db.execute('SELECT data FROM blocks WHERE hash=?', (key,)).fetchone()
        _require(row and type(row[0]) is bytes and len(row[0]) <= CHUNK, 'missing or oversized block')
        raw = row[0]
        if not height:
            _require(len(raw) == size and _leaf(raw) == key, 'corrupt leaf')
            return raw
        _require(hashlib.sha256(raw).hexdigest() == key, 'corrupt branch')
        obj = json.loads(raw)
        _require(type(obj) is list and len(obj) == 2 and obj[0] == 'branch' and _json(obj).encode() == raw)
        children = obj[1]
        _require(type(children) is list and 1 <= len(children) <= FANOUT)
        _require(
            all(
                type(x) is list
                and len(x) == 2
                and type(x[0]) is str
                and len(x[0]) == 64
                and type(x[1]) is int
                and x[1] > 0
                for x in children
            )
        )
        _require(sum(c[1] for c in children) == size, 'incorrect subtree size')
        return children

    @contextmanager
    def workspace(self, *, expected, evidence=None):
        _require(self.writable and not self.db.in_transaction, 'writable package required')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            _require(expected == self.head, 'stale generation')
            batch = Workspace(self, expected, {} if evidence is None else evidence)
            self._batch = batch
            yield batch
            batch._publish()
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        finally:
            self._batch = None

    def snapshot(self, path):
        _require(not self.db.in_transaction, 'active transaction')
        path = Path(path)
        with path.open('xb'):
            pass
        try:
            with closing(sqlite3.connect(path)) as db:
                self.db.backup(db, pages=256)
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    def verify(self, *, expected=None):
        _require(not self.db.in_transaction)
        self.db.execute('BEGIN')
        try:
            head = self.head
            _require(expected is None or expected == head, 'unexpected head')
            previous = None
            seq = 0
            count = 0
            self.db.execute(
                'CREATE TEMP TABLE verified(hash TEXT PRIMARY KEY,size INTEGER,height INTEGER) WITHOUT ROWID'
            )

            def check(key, n, h):
                old = self.db.execute('SELECT size,height FROM verified WHERE hash=?', (key,)).fetchone()
                if old:
                    _require(old == (n, h))
                    return
                block = self._block(key, n, h)
                if h:
                    for child, length in block:
                        check(child, length, h - 1)
                self.db.execute('INSERT INTO verified VALUES(?,?,?)', (key, n, h))

            for i, point, parent in self.db.execute('SELECT * FROM generations ORDER BY seq'):
                _require(i == seq and previous == parent, 'broken generation chain')
                changes = []
                for row in self.db.execute('SELECT * FROM changes WHERE seq=? ORDER BY position', (i,)):
                    _, pos, digest, key, rep, prior, revision, prev, text = row
                    _require(
                        pos == len(changes) < 4096 and _hash(['change', *row[3:]]) == digest, 'invalid change'
                    )
                    _object(text)
                    _require(
                        self._latest(key, rep, i - 1) == (prior, prev) and prior != revision, 'broken lineage'
                    )
                    if revision:
                        value = Resource(self, revision)
                        _require((value.resource_id, value.representation_id) == (key, rep))
                        if value.kind == 'org.ozma.relationship/1':
                            triple = tuple(_id(value.metadata[k]) for k in ('subject', 'predicate', 'object'))
                            _require(
                                self.db.execute(
                                    'SELECT subject,predicate,object FROM relations WHERE revision=?',
                                    (revision,),
                                ).fetchone()
                                == triple,
                                'relationship index mismatch',
                            )
                        check(value.root, value.size, value.height)
                    else:
                        _require(revision is None)
                    changes.append(digest)
                    count += 1
                _require(
                    bool(i) == bool(changes) and _hash(['generation', self.id, i, parent, changes]) == point,
                    'invalid generation',
                )
                previous = point
                seq += 1
            _require(
                previous == head and self.db.execute('SELECT count(*) FROM changes').fetchone() == (count,)
            )
            return {
                'head': head,
                'generations': seq,
                'changes': count,
                'blocks': self.db.execute('SELECT count(*) FROM verified').fetchone()[0],
            }
        finally:
            self.db.rollback()


class Workspace:
    def __init__(self, pack, head, evidence):
        self.pack = pack
        self.base = head
        self.seq = pack._seq(head) + 1
        self.text = _json(evidence)
        _object(self.text)
        self.pending = {}
        self.generation = None

    def _store(self, data, children=None):
        if children is None:
            key = _leaf(data)
            n = len(data)
        else:
            data = _json(['branch', children]).encode()
            key = hashlib.sha256(data).hexdigest()
            n = sum(x[1] for x in children)
        if self.pack.db.execute('INSERT OR IGNORE INTO blocks VALUES(?,?)', (key, data)).rowcount == 0:
            _require(
                self.pack.db.execute('SELECT data FROM blocks WHERE hash=?', (key,)).fetchone() == (data,),
                'corrupt existing block',
            )
        return key, n

    def _tree(self, source):
        levels = [[]]

        def add(level, pair):
            if level == len(levels):
                levels.append([])
            levels[level].append(pair)
            if len(levels[level]) == FANOUT:
                add(level + 1, self._store(None, levels[level]))
                levels[level] = []

        if isinstance(source, bytes):
            source = io.BytesIO(source)
        while True:
            data = source.read(CHUNK)
            _require(type(data) is bytes and len(data) <= CHUNK, 'expected binary stream')
            if not data:
                break
            while len(data) < CHUNK:
                extra = source.read(CHUNK - len(data))
                _require(type(extra) is bytes and len(data) + len(extra) <= CHUNK)
                if not extra:
                    break
                data += extra
            add(0, self._store(data))
        if not any(levels):
            add(0, self._store(b''))
        for h, level in enumerate(levels):
            if not level:
                continue
            if h == len(levels) - 1 and len(level) == 1:
                return *level[0], h
            add(h + 1, self._store(None, level))

    def _active(self):
        _require(
            self.pack.db.in_transaction
            and self.generation is None
            and self.pack.head == self.base
            and getattr(self.pack, '_batch', None) is self,
            'closed workspace',
        )

    def _stage(self, key, rep, revision):
        self._active()
        pair = (_id(key), _id(rep))
        _require(pair not in self.pending and len(self.pending) < 4096, 'duplicate binding or full batch')
        prior, previous = self.pack._latest(key, rep, self.seq - 1)
        _require(prior != revision, 'unchanged binding')
        self.pending[pair] = (prior, revision, previous)
        return revision

    def _revision(self, key, rep, kind, text, tree):
        meta = _object(text)
        if 'path' in meta:
            _path(meta['path'])
        row = (_id(key), _id(rep), _id(kind), text, *tree)
        revision = _hash(['revision', *row])
        self.pack.db.execute('INSERT OR IGNORE INTO revisions VALUES(?,?,?,?,?,?,?,?)', (revision, *row))
        if kind == 'org.ozma.relationship/1':
            triple = tuple(_id(meta.get(k)) for k in ('subject', 'predicate', 'object'))
            self.pack.db.execute('INSERT OR IGNORE INTO relations VALUES(?,?,?,?)', (revision, *triple))
        return self._stage(key, rep, revision)

    def put(self, key, source, *, rep='native', kind='bytes', metadata=None):
        self._active()
        return self._revision(key, rep, kind, _json({} if metadata is None else metadata), self._tree(source))

    def ocelot(self, key, source, *, seed=True, rep='native', metadata=None):
        from .ocelot_data import Seed, Graph

        cls = Seed if seed else Graph
        revision = self.put(key, source, rep=rep, kind=cls.schema, metadata=metadata)
        stored = Resource(self.pack, revision)
        with stored.open() as stream, cls.aperture(stream) as view:
            for section in view.sections:
                with tempfile.TemporaryFile() as index:
                    for start, stop in view.spans(section):
                        index.write(struct.pack('<QQ', start, stop - start))
                    index.seek(0)
                    self.put(
                        key,
                        index,
                        rep='index:' + rep + ':' + section,
                        kind='org.ozma.ocelot.ranges/1',
                        metadata={'source': revision},
                    )
        return revision

    def retire(self, key, rep='native'):
        self._stage(key, rep, None)

    def relate(self, key, subject, predicate, target, *, status='declared', evidence=None):
        return self.put(
            key,
            b'',
            kind='org.ozma.relationship/1',
            metadata=dict(
                subject=subject, predicate=predicate, object=target, status=_id(status), evidence=evidence
            ),
        )

    def ledger(self, ledger, *, prefix='delta'):
        """Copy causal records in source order, retaining the original Delta points."""
        from .delta_ledger import _json as canonical

        with closing(sqlite3.connect(Path(ledger.path).resolve().as_uri() + '?mode=ro', uri=True)) as source:
            count = 0
            for seq, point, scope, kind, text, edges in source.execute(
                'SELECT seq,point,scope,kind,ref,parents FROM delta_ledger ORDER BY seq'
            ):
                ref = json.loads(text)
                parents = json.loads(edges)
                _require(
                    hashlib.sha256(canonical([scope, kind, ref, parents]).encode()).hexdigest() == point,
                    'corrupt Delta event',
                )
                event = dict(point=point, scope=scope, kind=kind, ref=ref, parents=parents)
                body = _json(event).encode()
                _require(len(body) <= 8388608, 'event exceeds restore aperture')
                self.put(f'{prefix}:{seq:020d}:{point}', body, kind='org.ozma.delta.event/1')
                count += 1
            return count

    def patch(self, key, offset, data, *, rep='native', expected):
        self._active()
        r = self.pack.resolve(key, rep)
        _require(r.revision == expected, 'stale revision')
        _require(
            type(data) is bytes
            and type(offset) is int
            and 0 <= offset
            and 0 < len(data) <= 8 * 1024**2
            and offset + len(data) <= r.size,
            'invalid patch',
        )

        def edit(digest, size, height, start):
            if start >= offset + len(data) or start + size <= offset:
                return digest, size
            block = self.pack._block(digest, size, height)
            if not height:
                a = max(start, offset)
                b = min(start + size, offset + len(data))
                return self._store(block[: a - start] + data[a - offset : b - offset] + block[b - start :])
            children = []
            for child, n in block:
                children.append(edit(child, n, height - 1, start))
                start += n
            return self._store(None, children)

        pair = edit(r.root, r.size, r.height, 0)
        return self._revision(key, rep, r.kind, _json(r.metadata), (*pair, r.height))

    def _publish(self):
        self._active()
        _require(self.pending, 'empty generation')
        changes = []
        for (key, rep), (prior, revision, previous) in sorted(self.pending.items()):
            row = (key, rep, prior, revision, previous, self.text)
            digest = _hash(['change', *row])
            self.pack.db.execute(
                'INSERT INTO changes VALUES(?,?,?,?,?,?,?,?,?)', (self.seq, len(changes), digest, *row)
            )
            changes.append(digest)
        self.generation = _hash(['generation', self.pack.id, self.seq, self.base, changes])
        self.pack.db.execute('INSERT INTO generations VALUES(?,?,?)', (self.seq, self.generation, self.base))
