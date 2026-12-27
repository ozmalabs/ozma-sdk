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
from collections import OrderedDict
from contextlib import closing, contextmanager
from pathlib import Path, PurePosixPath

from .ozmafs import PinnedFile, namespace

MAGIC = 0x4F5A504B
CHUNK = 65536
PAGE = 4096
GROUP_LEAF = 16384
_LAYOUTS = ('stream', 'paged', 'grouped')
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


class _Partitions:
    """Fixed digest assignments. Entries and lifetime counters stay on the handle."""

    def __init__(self, limit, quotas, claims):
        _require(type(quotas) is dict and 1 <= len(quotas) <= 64, 'invalid cache partitions')
        self.quotas = quotas.copy()
        for name, quota in self.quotas.items():
            _id(name)
            _require(type(quota) is int and quota >= 0, 'invalid partition quota')
        _require(sum(self.quotas.values()) <= limit, 'partition quotas exceed cache quota')
        _require(type(claims) in (list, tuple) and len(claims) <= 65536, 'invalid partition claims')
        self.owner = {}
        for pair in claims:
            _require(type(pair) is tuple and len(pair) == 2, 'invalid partition claim')
            key, name = pair
            _require(type(key) is str and len(key) == 64 and all(c in '0123456789abcdef' for c in key),
                     'invalid partition digest')
            if name is not None:
                _id(name)
            # Unknown and conflicting claims are sticky, independent of input order.
            if name not in self.quotas or self.owner.get(key, name) != name:
                name = None
            self.owner[key] = name
        self.lru = {name: OrderedDict() for name in self.quotas}
        self.used = dict.fromkeys(self.quotas, 0)

    def info(self):
        return {name: dict(max_bytes=quota, resident_bytes=self.used[name], resident=tuple(self.lru[name]))
                for name, quota in self.quotas.items()}

    def clear(self):
        for name, keys in self.lru.items():
            keys.clear()
            self.used[name] = 0


class _ThinCache:
    """One read-only handle, one immutable origin and authorization scope."""

    def __init__(self, origin, max_bytes, authorize, admit, admit_range, partitions, claims):
        _require(type(max_bytes) is int and max_bytes >= 0, 'invalid cache quota')
        _require(callable(origin) and callable(authorize) and callable(admit), 'missing cache policy or origin')
        _require(admit_range is None or callable(admit_range), 'invalid range admission callback')
        _require((partitions is None) == (claims is None), 'supply both partitions and claims')
        self.parts = None if partitions is None else _Partitions(max_bytes, partitions, claims)
        self.admit_range = admit_range
        self.origin = origin
        self.authorize = authorize
        self.admit = admit
        self.limit = max_bytes
        self.entries = OrderedDict()
        self.used = 0
        self.busy = False
        self.counts = dict(hits=0, misses=0, bypasses=0, fetches=0, admissions=0, evictions=0, errors=0)
        self.provider_bytes = 0
        self.cached_leaf_bytes = 0
        self.peak_bytes = 0

    def info(self):
        result = dict(self.counts, max_bytes=self.limit, resident_bytes=self.used,
                      resident=tuple(self.entries))
        if self.parts is not None:
            result['partitions'] = self.parts.info()
        return result

    def clear(self):
        self.entries.clear()
        self.used = 0
        if self.parts is not None:
            self.parts.clear()

    def discard(self, key):
        raw = self.entries.pop(key, None)
        if raw is None:
            return False
        self.used -= len(raw)
        if self.parts is not None:
            name = self.parts.owner[key]
            del self.parts.lru[name][key]
            self.parts.used[name] -= len(raw)
        self.counts['evictions'] += 1
        return True

    def read(self, origin, key, size, height, requested):
        _require(not self.busy, 'recursive cache callback')
        self.busy = True
        try:
            if origin is not self.origin:
                self.clear()
                raise ValueError('changed block origin')
            # Admission controls retention, never authority. Require a fresh
            # live grant even when the verified bytes are already resident.
            if self.authorize(key) is not True:
                raise PermissionError('shared block unavailable or denied')
            parts = self.parts
            limit = self.limit
            if parts is not None:
                name = parts.owner.get(key)
                limit = parts.quotas.get(name, 0)
            eligible = (not height and requested is not None and 0 < size <= limit
                        and self.admit(key, size) is True)
            if eligible and self.admit_range is not None:
                eligible = self.admit_range(key, size, *requested) is True
            if eligible and key in self.entries:
                raw = self.entries[key]
                if type(raw) is not bytes or len(raw) != size or size > CHUNK or _leaf(raw) != key:
                    self.clear()
                    raise ValueError('corrupt cached leaf')
                self.entries.move_to_end(key)
                if parts is not None:
                    parts.lru[name].move_to_end(key)
                self.counts['hits'] += 1
                self.cached_leaf_bytes += len(raw)
                return raw
            if requested is not None and not eligible:
                self.discard(key)
            self.counts['misses' if eligible else 'bypasses'] += 1
            self.counts['fetches'] += 1
            raw = origin(key)
            if type(raw) is bytes:
                self.provider_bytes += len(raw)
            _require(type(raw) is bytes and len(raw) <= CHUNK, 'invalid shared block')
            if height:
                return raw  # The caller validates branch structure; never retain it.
            _require(len(raw) == size and _leaf(raw) == key, 'corrupt leaf')
            if eligible:
                if parts is None:
                    while self.used + size > limit:
                        self.discard(next(iter(self.entries)))
                else:
                    keys = parts.lru[name]
                    while parts.used[name] + size > limit:
                        self.discard(next(iter(keys)))
                    keys[key] = None
                    parts.used[name] += size
                self.entries[key] = raw
                self.used += size
                if self.used > self.peak_bytes:
                    self.peak_bytes = self.used
                self.counts['admissions'] += 1
            return raw
        except Exception:
            self.counts['errors'] += 1
            self.discard(key)
            raise
        finally:
            self.busy = False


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
        item = self.pack._block(key, size, height, requested=(offset, count))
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
        if not length:
            return b''
        data = b''.join(self._parts(self.root, self.size, self.height, offset, length))
        _require(len(data) == length, 'incomplete range')
        return data

    def pinned(self):
        if self.kind == 'org.ozma.frame/1':
            from .ozmapack_codec import decode

            return decode(self.encoded(), keys=self.pack.keys, require_key=self.metadata.get('required_key'))
        return self.encoded()

    def encoded(self):
        return PinnedFile(self.revision, self.size, self.read)

    def open(self):
        return self.pinned().open()

    def nested(self):
        _require(
            self.kind == 'org.ozma.pack/1'
            or self.kind == 'org.ozma.frame/1'
            and self.metadata.get('content_kind') == 'org.ozma.pack/1',
            'expected nested volume',
        )
        return Package.open(self.pinned(), keys=self.pack.keys)

    def extents(self):
        """Yield logical offset, physical offset, size and leaf digest for aligned volumes."""
        _require(self.pack.volume, 'no aligned extent map')

        def walk(key, size, height, offset):
            if not height:
                row = self.pack.db.execute('SELECT data FROM blocks WHERE hash=?', (key,)).fetchone()
                _require(row)
                start, n = self.pack.volume.span(row[0])
                _require(n == size)
                yield offset, start, n, key
            else:
                for child, n in self.pack._block(key, size, height):
                    yield from walk(child, n, height - 1, offset)
                    offset += n

        yield from walk(self.root, self.size, self.height, 0)

    def history(self):
        return self.pack.history(self.resource_id, self.representation_id)

    def restore(self, path, *, mode='independent'):
        """Publish a new, verified file. Never overwrite or silently change sharing policy."""
        _require(mode in ('independent', 'shared'), 'invalid restore mode')
        _require(self.kind != 'org.ozma.link/1', 'resolve link before restoration')
        if mode == 'shared':
            _require(self.kind != 'org.ozma.frame/1', 'decoded resources require independent restore')
            return self.reflink(path)
        path = Path(path)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / 'resource'
            expected = hashlib.sha256()
            with self.open() as src, staged.open('x+b') as out:
                while data := src.read(262144):
                    expected.update(data)
                    _require(out.write(data) == len(data), 'short restore')
                out.flush()
                os.fsync(out.fileno())
                out.seek(0)
                _require(
                    hashlib.file_digest(out, 'sha256').digest() == expected.digest(),
                    'restore readback mismatch',
                )
            os.chmod(staged, 0o600)
            os.link(staged, path)

    def reflink(self, path):
        """Clone contiguous runs into a new host file, checking all cloned bytes."""
        from .ozmapack_disk import clone_range

        volume = self.pack.volume
        _require(volume and not volume.provider and self.size > 0, 'expected local aligned data')
        path = Path(path)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / 'resource'
            with staged.open('x+b') as out:
                start = None
                total = target = 0
                for logical, physical, length, _ in self.extents():
                    if start is None or physical != start + total:
                        if start is not None:
                            clone_range(volume.file.fileno(), out.fileno(), start, total, target)
                        start = physical
                        total = 0
                        target = logical
                    total += length
                clone_range(volume.file.fileno(), out.fileno(), start, total, target)
                os.fsync(out.fileno())
                _require(os.fstat(out.fileno()).st_size == self.size)
                for logical, _, length, digest in self.extents():
                    _require(_leaf(os.pread(out.fileno(), length, logical)) == digest, 'cloned bytes differ')
            os.chmod(staged, 0o600)
            os.link(staged, path)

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
    _thin_cache = None

    def __init__(self, path, *, writable=False, keys=None, require_key=None, blocks=None):
        self.blocks = blocks
        self.keys = keys
        self.path = None if isinstance(path, PinnedFile) else Path(path).resolve(strict=True)
        from .ozmapack_disk import Volume
        from .ozmapack_codec import MAGIC as FRAMED, decode

        self._outer = None
        if self.path is not None:
            with self.path.open('rb') as f:
                encoded = f.read(8) == FRAMED
            if encoded:
                _require(not writable, 'sealed package is immutable')
                self._outer = self.path.open('rb')
                fd = self._outer.fileno()
                path = PinnedFile('frame', os.fstat(fd).st_size, lambda a, n: os.pread(fd, n, a))
                self.path = None
        if isinstance(path, PinnedFile) and path.read(0, 8) == FRAMED:
            path = decode(path, keys=keys, require_key=require_key)
        else:
            _require(require_key is None, 'expected sealed volume')
        self.volume = None
        if self.path is None:
            try:
                self.volume = Volume(path, writable)
            except BaseException:
                if self._outer:
                    self._outer.close()
                raise
        else:
            with self.path.open('rb') as f:
                if f.read(16) != b'SQLite format 3\0':
                    self.volume = Volume(self.path, writable)
        catalog = self.volume.catalog if self.volume else self.path
        self.writable = writable
        self.db = sqlite3.connect(
            catalog.as_uri() + ('?mode=rw' if writable else '?mode=ro'),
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
                and db.execute('PRAGMA user_version').fetchone() == ((2,) if self.volume else (1,)),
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
            _require(self.head and (not self.volume or self.volume.head == self.head))
        except BaseException:
            self.close()
            raise

    @classmethod
    def create(cls, path, *, package_id=None, alignment=None, keys=None):
        if alignment is not None:
            with tempfile.TemporaryDirectory() as tmp:
                with cls.create(Path(tmp) / 'new', package_id=package_id) as src:
                    src.snapshot(path, alignment=alignment)
            return cls.open(path, writable=True, keys=keys)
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
            return cls(path, writable=True, keys=keys)
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    @classmethod
    def open(cls, path, *, writable=False, keys=None, require_key=None, blocks=None):
        return cls(path, writable=writable, keys=keys, require_key=require_key, blocks=blocks)

    def enable_block_cache(self, *, max_bytes, authorize, admit, admit_range=None,
                           partitions=None, claims=None):
        """Enable volatile thin-leaf caching for this read-only handle only.

        authorize(key) must check live access and origin presence on every
        request. admit(key, size) opts each eligible block into reuse. Only
        literal True grants either decision. Optional admit_range(key, size,
        offset, length) can further restrict reuse and retention: it must return
        True for the requested slice within this leaf. Keep origin and scope fixed.
        Optional partitions maps names to fixed byte quotas. Supply claims as
        (digest, name) pairs; absent, unknown or conflicting names bypass retention.
        """
        _require(not self.writable and not self.volume and self._thin_cache is None,
                 'cache requires an uncached read-only compact package')
        self.db.execute('SELECT 1')
        self._thin_cache = _ThinCache(self.blocks, max_bytes, authorize, admit, admit_range, partitions, claims)

    def block_cache_info(self):
        """Snapshot of counters and resident leaf IDs from least to most recently used."""
        return self._thin_cache.info() if self._thin_cache is not None else None

    def block_cache_peak_bytes(self):
        """Maximum simultaneous resident leaf bytes since enablement, or None if disabled.

        Includes admissions within a range even when a later leaf fails.
        Clearing or evicting entries preserves the peak; closing drops it.
        """
        cache = self._thin_cache
        return cache.peak_bytes if cache is not None else None

    def block_cache_traffic(self):
        """Per-handle byte totals since cache enablement, or None if disabled.

        provider_bytes counts exact bytes objects returned by the external
        provider, including bypasses, verification, hydration, external branches
        and rejected byte strings. Wrong types and raised calls add zero.
        cached_leaf_bytes counts whole verified leaves returned on cache hits.
        A partial read counts the whole block; earlier blocks still count if a
        later block fails. Local reads and denied requests add nothing. Clearing
        entries preserves both totals; closing the handle drops them.
        """
        cache = self._thin_cache
        if cache is None:
            return None
        return dict(provider_bytes=cache.provider_bytes, cached_leaf_bytes=cache.cached_leaf_bytes)

    def evict_block(self, key):
        """Drop one cached leaf, returning whether it was resident."""
        return self._thin_cache is not None and self._thin_cache.discard(key)

    def clear_block_cache(self):
        """Release all cached leaves without resetting lifetime counters."""
        if self._thin_cache is not None:
            self._thin_cache.clear()

    def close(self):
        self.clear_block_cache()
        self._thin_cache = None
        self.db.close()
        if self.volume:
            self.volume.close()
        if self._outer:
            self._outer.close()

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

    def follow(self, key, resolver, rep='native', *, at=None, depth=16):
        """Caller owns resolved package lifetimes and authorizes each lookup."""
        _require(type(depth) is int and 0 <= depth <= 64)
        current = self.resolve(key, rep, at=at)
        seen = set()
        while current.kind == 'org.ozma.link/1':
            marker = (current.pack.id, current.revision)
            _require(marker not in seen and len(seen) < depth, 'link cycle or depth exceeded')
            seen.add(marker)
            link = current.metadata['target']
            target = resolver(link['package'], link['generation'])
            _require(target.id == link['package'], 'wrong linked package')
            current = target.resolve(link['resource'], link['rep'], at=link['generation'])
            _require(current.revision == link['revision'], 'wrong linked revision')
        return current

    def files(self, *, at=None, resolver=None):
        return namespace(
            (
                r.metadata['path'],
                (
                    self.follow(r.resource_id, resolver, r.representation_id, at=at)
                    if r.kind == 'org.ozma.link/1'
                    else r
                ).pinned(),
            )
            for r in self.resources(at=at)
            if 'path' in r.metadata and (resolver or r.kind != 'org.ozma.link/1')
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

    def block(self, key):
        """Read a local immutable block for an explicitly authorized peer."""
        row = self.db.execute('SELECT data FROM blocks WHERE hash=?', (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        _require(type(row[0]) is bytes and len(row[0]) <= CHUNK, 'oversized block')
        raw = self.volume.read(row[0]) if self.volume else row[0]
        _require(_leaf(raw) == key or hashlib.sha256(raw).hexdigest() == key, 'corrupt block')
        return raw

    def standalone(self, path):
        """Restore all referenced blocks locally, including past generations, with fresh writes."""
        _require(not self.db.in_transaction)
        path = Path(path)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / 'standalone'
            self.db.execute('BEGIN')
            try:
                head = self.head
                with closing(sqlite3.connect(staged)) as db, db:
                    db.executescript(f'PRAGMA application_id={MAGIC};PRAGMA user_version=1;' + DDL)
                    for table in ('package', 'revisions', 'generations', 'changes', 'relations'):
                        for row in self.db.execute('SELECT * FROM ' + table):
                            db.execute(
                                'INSERT INTO ' + table + ' VALUES(' + ','.join('?' * len(row)) + ')', row
                            )

                    def copy(key, size, height):
                        if db.execute('SELECT 1 FROM blocks WHERE hash=?', (key,)).fetchone():
                            return
                        data = self._block(key, size, height)
                        if height:
                            for child, n in data:
                                copy(child, n, height - 1)
                            data = _json(['branch', data]).encode()
                        db.execute('INSERT INTO blocks VALUES(?,?)', (key, data))

                    for key, size, height in self.db.execute('SELECT root,size,height FROM revisions'):
                        _require(type(height) is int and 0 <= height <= 16)
                        copy(key, size, height)
            finally:
                self.db.rollback()
            with Package.open(staged) as check:
                check.verify(expected=head)
            os.chmod(staged, 0o600)
            os.link(staged, path)

    def _block(self, key, size, height, *, requested=None, branch_guard=None):
        try:
            raw = self.block(key)
        except KeyError:
            if self._thin_cache is not None:
                raw = self._thin_cache.read(self.blocks, key, size, height, requested)
                if not height:
                    return raw
            else:
                _require(self.blocks is not None, 'missing shared block')
                raw = self.blocks(key)
                _require(type(raw) is bytes and len(raw) <= CHUNK, 'invalid shared block')
        if not height:
            _require(len(raw) == size and _leaf(raw) == key, 'corrupt leaf')
            return raw
        _require(hashlib.sha256(raw).hexdigest() == key, 'corrupt branch')
        if branch_guard is not None:
            branch_guard(raw)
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

    def thin(self, path, *, publish):
        """Copy a catalog and branches, publishing leaves by content ID to an external store."""
        _require(not self.volume and not self.db.in_transaction, 'thin export requires local SQLite layout')
        path = Path(path)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / 'thin'
            with closing(sqlite3.connect(staged)) as db, db:
                db.executescript(f'PRAGMA application_id={MAGIC};PRAGMA user_version=1;' + DDL)
                self.db.execute('BEGIN')
                try:
                    for table in ('package', 'revisions', 'generations', 'changes', 'relations'):
                        for row in self.db.execute('SELECT * FROM ' + table):
                            db.execute(
                                'INSERT INTO ' + table + ' VALUES(' + ','.join('?' * len(row)) + ')', row
                            )
                    for key, raw in self.db.execute('SELECT hash,data FROM blocks'):
                        if _leaf(raw) == key:
                            publish(key, raw)
                        else:
                            _require(hashlib.sha256(raw).hexdigest() == key, 'corrupt branch')
                            db.execute('INSERT INTO blocks VALUES(?,?)', (key, raw))
                finally:
                    self.db.rollback()
            os.chmod(staged, 0o600)
            os.link(staged, path)

    def _validate_file_limit(self, max_file_bytes):
        if max_file_bytes is not None:
            _require(type(max_file_bytes) is int and 0 <= max_file_bytes < 2**63, 'invalid file byte limit')
            _require(self.volume is not None, 'file limit requires aligned package')

    @contextmanager
    def workspace(self, *, expected, evidence=None, max_file_bytes=None):
        """Optionally bound the aligned package's absolute file length in bytes.

        Includes existing suffixes, alignment gaps and the published catalog.
        Excludes allocated space and temporary files. Physical imports are disabled
        under a limit. Let errors escape to roll back; unpublished bytes can remain
        within the limit. Reopen after publication failure.
        """
        _require(self.writable and not self.db.in_transaction, 'writable package required')
        self._validate_file_limit(max_file_bytes)
        if self.volume:
            self.volume.begin(max_file_bytes)
        try:
            self.db.execute('BEGIN IMMEDIATE')
            _require(expected == self.head, 'stale generation')
            batch = Workspace(self, expected, {} if evidence is None else evidence)
            self._batch = batch
            yield batch
            batch._publish()
            self.db.commit()
            if self.volume:
                try:
                    self.volume.publish(batch.generation)
                except BaseException:
                    self.writable = False
                    self.db.close()
                    raise
        except BaseException:
            if self.writable:
                self.db.rollback()
            raise
        finally:
            self._batch = None
            if self.volume:
                self.volume.unlock()

    def seal(self, path, *, codec, keys=None, alignment=4096):
        from .ozmapack_codec import encode

        path = Path(path)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            raw = Path(tmp) / 'image'
            encoded = Path(tmp) / 'sealed'
            self.snapshot(raw, alignment=alignment)
            with raw.open('rb') as inp, encoded.open('xb') as out:
                encode(inp, out, codec=codec, keys=keys)
                os.fsync(out.fileno())
            os.chmod(encoded, 0o600)
            os.link(encoded, path)

    def snapshot(self, path, *, alignment=None, reflink=False, max_file_bytes=None):
        """Optionally cap the staged and published aligned snapshot's file length.

        Includes header slots, alignment gaps, blocks and the catalog. Excludes
        separate SQLite scratch files and filesystem allocation. A limit requires
        a non-reflink aligned destination; an aligned source inherits its alignment.
        """
        _require(not self.db.in_transaction, 'active transaction')
        if max_file_bytes is not None:
            _require(type(max_file_bytes) is int and 0 <= max_file_bytes < 2**63, 'invalid file byte limit')
            _require(not reflink, 'file limit does not support reflink')
            _require(alignment is not None or self.volume, 'file limit requires aligned snapshot')
        if reflink:
            _require(self.volume and alignment is None, 'physical snapshots require unchanged volume layout')
            return self.volume.reflink(path)
        if alignment is not None or self.volume:
            from .ozmapack_disk import export

            return export(self, path, self.volume.alignment if alignment is None else alignment,
                          max_file_bytes=max_file_bytes)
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


def _block_record(data, children):
    if children is None:
        return _leaf(data), len(data), data
    data = _json(['branch', children]).encode()
    return hashlib.sha256(data).hexdigest(), sum(x[1] for x in children), data


class _TreeBuilder:
    """Canonical packing shared by the writer and read-only cost sink."""

    def _page_group(self, data, unit=PAGE):
        # Keep a uniform extra level even for the last, short region. Branch
        # lengths let existing readers and copy-on-write edits find each page.
        pages = [self._store(data[i : i + unit]) for i in range(0, len(data), unit)]
        return self._store(None, pages)

    def _finish_tree(self, pair, height, layout, *, store=None):
        # Keep nonempty grouped trees one level above paged, including tiny
        # tails and exact capacities. Older appenders check height first.
        if layout == 'grouped' and pair[1]:
            if store is None:
                store = self._store
            pair = store(None, [pair])
            height += 1
        return *pair, height

    def _tree(self, source, physical=None, *, layout='stream'):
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
            if layout != 'stream':
                add(1, self._page_group(data, GROUP_LEAF if layout == 'grouped' else PAGE))
            else:
                add(0, self._store(data, physical=physical))
            if physical is not None:
                physical += len(data)
        if not any(levels):
            add(0, self._store(b''))
        for h, level in enumerate(levels):
            if not level:
                continue
            if h == len(levels) - 1 and len(level) == 1:
                return self._finish_tree(level[0], h, layout)
            add(h + 1, self._store(None, level))

class Workspace(_TreeBuilder):
    def __init__(self, pack, head, evidence):
        self.pack = pack
        self.base = head
        self.seq = pack._seq(head) + 1
        self.text = _json(evidence)
        _object(self.text)
        self.pending = {}
        self.generation = None

    def _edit_store(self, max_comparisons, max_comparison_bytes, max_new_blocks, max_new_bytes):
        """Return a store callable with a private allowance for this edit only."""
        limit_hits = max_comparisons is not None or max_comparison_bytes is not None
        limit_new = max_new_blocks is not None or max_new_bytes is not None
        if not limit_hits and not limit_new:
            return self._store
        for limit in (max_comparisons, max_comparison_bytes):
            _require(limit is None or (type(limit) is int and limit >= 0), 'invalid comparison limit')
        for limit in (max_new_blocks, max_new_bytes):
            _require(limit is None or (type(limit) is int and limit >= 0), 'invalid new block limit')

        def charge(size):
            nonlocal max_comparisons, max_comparison_bytes
            if max_comparisons is not None:
                _require(max_comparisons > 0, 'comparison count limit')
            if max_comparison_bytes is not None:
                _require(size <= max_comparison_bytes, 'comparison byte limit')
                max_comparison_bytes -= size
            if max_comparisons is not None:
                max_comparisons -= 1

        def charge_new(size):
            nonlocal max_new_blocks, max_new_bytes
            if max_new_blocks is not None:
                _require(max_new_blocks > 0, 'new block count limit')
            if max_new_bytes is not None:
                _require(size <= max_new_bytes, 'new block byte limit')
                max_new_bytes -= size
            if max_new_blocks is not None:
                max_new_blocks -= 1

        recorder = getattr(self, '_output_recorder', None)
        if recorder is not None:
            return recorder.bind(self, charge, charge_new)

        def store(data, children=None):
            return self._store(data, children, charge=charge if limit_hits else None,
                               charge_new=charge_new if limit_new else None)

        return store

    def _store(self, data, children=None, physical=None, *, charge=None, charge_new=None):
        key, n, data = _block_record(data, children)
        volume = self.pack.volume
        db = self.pack.db
        if charge is not None and volume is None:
            # SQLite can return a BLOB's byte length without fetching its payload.
            old = db.execute("SELECT CASE WHEN typeof(data)='blob' THEN length(data) ELSE -1 END "
                             "FROM blocks WHERE hash=?", (key,)).fetchone()
            if old:
                _require(old[0] == len(data), 'corrupt existing block')
                charge(old[0])
                old = db.execute('SELECT data FROM blocks WHERE hash=?', (key,)).fetchone()
                _require(old is not None, 'missing existing block')
        else:
            old = db.execute('SELECT data FROM blocks WHERE hash=?', (key,)).fetchone()
            if old and charge is not None:
                # The aligned catalog holds only a span descriptor.
                size = volume.span(old[0])[1]
                _require(size == len(data), 'corrupt existing block')
                charge(size)
        if old:
            _require((volume.read(old[0]) if volume else old[0]) == data, 'corrupt existing block')
        else:
            from .ozmapack_disk import SPAN

            if charge_new is not None:
                # Charge the prepared record before either storage path, even for an empty leaf.
                charge_new(len(data))
            stored = (
                SPAN.pack(physical, n) if physical is not None else volume.write(data) if volume else data
            )
            self.pack.db.execute('INSERT INTO blocks VALUES(?,?)', (key, stored))
        return key, n

    def _active(self):
        _require(
            self.pack.db.in_transaction
            and self.generation is None
            and self.pack.head == self.base
            and getattr(self.pack, '_batch', None) is self,
            'closed workspace',
        )

    def _check_binding_slot(self, key, rep):
        pair = (_id(key), _id(rep))
        _require(pair not in self.pending and len(self.pending) < 4096, 'duplicate binding or full batch')
        return pair

    def _stage(self, key, rep, revision):
        self._active()
        pair = self._check_binding_slot(key, rep)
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

    def put(
        self, key, source, *, rep='native', kind='bytes', metadata=None, codec=None, keys=None, reflink=False,
        layout='stream',
    ):
        """Write stream (default), paged (4 KiB) or grouped (16 KiB plain bytes).

        Layout is per write. Patching preserves the tree; replacing chooses anew.
        Tree shape contributes to revision identity. No host allocation is implied.
        """
        self._active()
        _require(type(layout) is str and layout in _LAYOUTS, 'unknown OzmaPack layout')
        if layout == 'grouped':
            _require(kind == 'bytes' and not reflink and codec is None,
                     'grouped layout requires plain bytes without reflink')
        elif layout == 'paged':
            _require(not reflink and codec is None and kind != 'org.ozma.frame/1',
                     'paged layout requires plain data without reflink')
        if reflink:
            _require(
                self.pack.volume and codec is None, 'physical sharing requires an untransformed local volume'
            )
            volume = self.pack.volume
            start, size = volume.import_range(source)
            pinned = PinnedFile('staged', size, lambda a, n: os.pread(volume.file.fileno(), n, start + a))
            with pinned.open() as stream:
                tree = self._tree(stream, physical=start)
            return self._revision(key, rep, kind, _json({} if metadata is None else metadata), tree)
        if codec is not None:
            from .ozmapack_codec import encode, Codec

            with tempfile.TemporaryFile() as output:
                encode(
                    io.BytesIO(source) if isinstance(source, bytes) else source,
                    output,
                    codec=codec,
                    keys=keys or self.pack.keys,
                )
                meta = {
                    **(metadata or {}),
                    'content_kind': kind,
                    'required_key': codec.key_id if isinstance(codec, Codec) else None,
                }
                return self.put(key, output, rep=rep, kind='org.ozma.frame/1', metadata=meta)
        text = _json({} if metadata is None else metadata)
        return self._revision(key, rep, kind, text, self._tree(source, layout=layout))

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

    def clone(self, key, source, *, rep='native', metadata=None):
        """Reflink an immutable tree. No payload I/O, including for encrypted resources."""
        self._active()
        _require(source.pack is self.pack, 'clone requires the same package')
        r = Resource(self.pack, source.revision)
        meta = dict(r.metadata)
        meta.pop('path', None)
        if metadata is not None:
            _require(not {'required_key', 'content_kind'}.intersection(metadata), 'protected codec metadata')
            meta.update(metadata)
        return self._revision(key, rep, r.kind, _json(meta), (r.root, r.size, r.height))

    def link(self, key, target, resource, rep='native', *, at=None, path=None):
        point = target.head if at is None else at
        value = target.resolve(resource, rep, at=point)
        meta = {
            'target': dict(
                package=target.id, generation=point, resource=resource, rep=rep, revision=value.revision
            )
        }
        if path is not None:
            meta['path'] = _path(path)
        return self.put(key, b'', kind='org.ozma.link/1', metadata=meta)

    def nest(self, key, package, *, codec=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'nested'
            package.snapshot(path, alignment=4096)
            with path.open('rb') as stream:
                return self.put(key, stream, kind='org.ozma.pack/1', codec=codec)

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

    def relayout(self, key, *, layout, expected, max_bytes, rep='native'):
        """Rebuild a bytes binding in the requested v1 layout, up to max_bytes logical bytes."""
        self._active()
        r = self.pack.resolve(key, rep)
        _require(r.revision == expected, 'stale revision')
        _require(r.kind == 'bytes', 'relayout requires plain bytes')
        _require(type(layout) is str and layout in _LAYOUTS, 'unknown OzmaPack layout')
        # Shared zero subtrees can encode huge logical files. Check before opening the reader.
        _require(type(max_bytes) is int and 0 <= max_bytes < 2**63, 'invalid logical byte limit')
        _require(r.size <= max_bytes, 'logical byte limit exceeded')
        _require(r.size, 'empty resource has no layout')
        _require((key, rep) not in self.pending and len(self.pending) < 4096, 'duplicate binding or full batch')
        with r.open() as source:
            tree = self._tree(source, layout=layout)
        _require(tree[1] == r.size, 'incomplete relayout')
        return self._revision(key, rep, r.kind, _json(r.metadata), tree)

    def append(self, key, data, *, layout, expected, rep='native'):
        """Extend a plain bytes binding using its explicit SDK tree shape.

        Empty files have no layout; the first append chooses it. Stream and
        paged inspect the right edge. Grouped checks all branch geometry.
        """
        return self._append(key, data, layout, expected, rep, None)

    def bounded_append(self, key, data, *, layout, expected, max_edges, max_leaf_bytes, rep='native',
                       max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Append locally with explicit nonnegative source decoding limits.

        max_edges counts child slots on every branch decode, including grouped
        inspection and tail rereads. max_leaf_bytes bounds the old tail leaf.
        max_comparisons and max_comparison_bytes independently bound output
        block hits and raw bytes compared per edit, including repeated hits.
        max_new_blocks and max_new_bytes bound new records and their raw
        payload bytes, including serialized branches. These are not I/O limits.
        None leaves that dimension uncapped. Propagate failures to roll back
        the workspace: earlier stores may already have occurred.
        """
        return self._append(key, data, layout, expected, rep, (max_edges, max_leaf_bytes),
                            max_comparisons, max_comparison_bytes, max_new_blocks, max_new_bytes)

    def _append(self, key, data, layout, expected, rep, limits, max_comparisons=None, max_comparison_bytes=None,
                max_new_blocks=None, max_new_bytes=None):
        self._active()
        r = self.pack.resolve(key, rep)
        _require(r.revision == expected, 'stale revision')
        _require(r.kind == 'bytes', 'append requires plain bytes')
        _require(type(layout) is str and layout in _LAYOUTS, 'unknown OzmaPack layout')
        _require(type(data) is bytes and 0 < len(data) <= 8 * 1024**2
                 and r.size + len(data) < 2**63, 'invalid append')

        if limits is not None:
            _require(all(type(n) is int and n >= 0 for n in limits), 'invalid append limit')
            _require(self.pack.blocks is None and (self.pack.volume is None or self.pack.volume.provider is None),
                     'bounded append requires local blocks')
            remaining, leaf_bytes = limits
            store = self._edit_store(max_comparisons, max_comparison_bytes, max_new_blocks, max_new_bytes)
        if layout == 'grouped' and r.size:
            from .ozmapack_layout import _inspect_tree

            _require(self.pack.blocks is None and (self.pack.volume is None or self.pack.volume.provider is None),
                     'grouped append requires local blocks')
            if limits is None:
                compatible, _, _, _ = _inspect_tree(self.pack, r, 8192, 65536)
            else:
                compatible, _, _, used = _inspect_tree(self.pack, r, 8192, min(65536, remaining), strict=True)
                remaining -= used
            _require(layout in compatible, 'tree does not match append layout')
        if limits is None:
            return self._append_tail(r, data, layout)

        from .ozmapack_layout import _guard_branch

        def read(digest, size, height):
            nonlocal remaining
            if not height:
                # The right-edge walk ends immediately after this single leaf.
                _require(size <= leaf_bytes, 'append leaf byte limit')
                return self.pack._block(digest, size, height)
            _require(remaining > 0, 'append edge limit')
            children = self.pack._block(digest, size, height, branch_guard=lambda raw:
                                        _guard_branch(raw, remaining, 'append edge limit'))
            remaining -= len(children)
            return children

        self._check_binding_slot(key, rep)
        return self._append_tail(r, data, layout, read=read, store=store)

    def _append_tail(self, r, data, layout, *, read=None, store=None):
        # Internal mutation step. Both callers validate grouped geometry and
        # resolve the exact binding in the active workspace before reaching it.
        key, rep = r.resource_id, r.representation_id
        if read is None:
            read = self.pack._block
        if store is None:
            store = self._store
        mismatch = 'tree does not match append layout'
        digest, size, height = r.root, r.size, r.height
        if layout == 'grouped' and size:
            digest = read(digest, size, height)[0][0]
            height -= 1
        # At each height retain completed nodes by reference.
        paged = layout != 'stream'
        unit = {'stream': CHUNK, 'paged': PAGE, 'grouped': GROUP_LEAF}[layout]
        capacity = [unit]
        while capacity[-1] < r.size or (paged and r.size and len(capacity) == 1):
            capacity.append(CHUNK if paged and len(capacity) == 1 else capacity[-1] * FANOUT)
        _require(height == len(capacity) - 1, mismatch)
        prefix = [[] for _ in capacity]
        tail = b''
        for h in range(height, -1, -1):
            if size == capacity[h]:
                prefix[h].append((digest, size))
                break
            block = read(digest, size, h)
            if not h:
                tail = block
                break
            child_size = capacity[h - 1]
            _require(all(n == child_size for _, n in block[:-1]) and block[-1][1] <= child_size,
                     mismatch)
            prefix[h - 1] = block[:-1]
            digest, size = block[-1]

        # Close the short leaf, then carry new nodes upwards in ordered groups.
        # Even one page needs its group; a single stream leaf is already a root.
        first = min(unit - len(tail), len(data))
        nodes = [store(tail + data[:first])]
        nodes.extend(store(data[i:i + unit]) for i in range(first, len(data), unit))
        h = 0
        while True:
            if h < len(prefix):
                nodes = prefix[h] + nodes
            if len(nodes) == 1 and h >= height and (h or not paged):
                tree = self._finish_tree(nodes[0], h, layout, store=store)
                return self._revision(key, rep, r.kind, _json(r.metadata), tree)
            width = CHUNK // unit if paged and not h else FANOUT
            nodes = [store(None, nodes[i:i + width]) for i in range(0, len(nodes), width)]
            h += 1

    def truncate(self, key, size, *, layout, expected, rep='native'):
        """Resize paged bytes, zero-filling growth and discarding any removed suffix."""
        _require(type(size) is int and 0 <= size < 2**63, 'invalid truncate')
        return self._paged_edit(key, rep, layout, expected, size, 0, 0, None)

    def punch(self, key, offset, length, *, layout, expected, rep='native'):
        """Zero the in-file part of a range without changing length or promising reclamation."""
        _require(type(length) is int and 0 < length < 2**63, 'invalid punch')
        return self._paged_edit(key, rep, layout, expected, None, offset, length, None)

    def sparse_write(self, key, offset, data, *, layout, expected, rep='native'):
        """Write up to 8 MiB to paged bytes, extending through a logical zero gap if needed."""
        _require(type(data) is bytes and 0 < len(data) <= 8 * 1024**2, 'invalid sparse write')
        return self._paged_edit(key, rep, layout, expected, None, offset, len(data), data)

    def paged_truncate(self, key, size, *, expected, max_nodes, max_edges, rep='native',
                        max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Resize paged bytes, zero-filling growth. See sparse write for limits."""
        _require(type(size) is int and 0 <= size < 2**63, 'invalid truncate')
        return self._bounded_edit('paged', key, rep, expected, max_nodes, max_edges, size, 0, 0, None,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def paged_punch(self, key, offset, length, *, expected, max_nodes, max_edges, rep='native',
                        max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Zero an in-file paged range without promising physical reclamation."""
        _require(type(length) is int and 0 < length < 2**63, 'invalid punch')
        return self._bounded_edit('paged', key, rep, expected, max_nodes, max_edges, None, offset, length, None,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def paged_sparse_write(self, key, offset, data, *, expected, max_nodes, max_edges, rep='native',
                        max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Write 1 byte through 8 MiB to paged bytes with a logical zero gap.

        Requires a trusted local paged tree or an empty binding. max_nodes
        (0..32768) and max_edges (0..262144) bound source shape inspection.
        Verify integrity separately. No layout conversion or allocation promise.

        max_leaf_bytes limits full old leaf bytes read, counting repeats and
        excluding output comparisons. None leaves source leaf reads uncapped.
        max_comparisons and max_comparison_bytes independently limit output
        block hits and raw bytes compared per edit, including repeated hits.
        max_new_blocks and max_new_bytes bound new records and their raw
        payload bytes, including serialized branches. These are not I/O limits.
        None leaves that dimension uncapped. Earlier stores may precede refusal.
        max_rebuild_edges enables strict inspection and separately limits decoded
        child slots on every rebuild read, including repeats. Propagate refusals
        out of the workspace to roll back the batch. None keeps ordinary behavior.
        """
        _require(type(data) is bytes and 0 < len(data) <= 8 * 1024**2, 'invalid sparse write')
        return self._bounded_edit('paged', key, rep, expected, max_nodes, max_edges, None, offset, len(data), data,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def grouped_truncate(self, key, size, *, expected, max_nodes, max_edges, rep='native',
                        max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Resize grouped bytes, zero-filling growth. See sparse write for limits."""
        _require(type(size) is int and 0 <= size < 2**63, 'invalid truncate')
        return self._grouped_edit(key, rep, expected, max_nodes, max_edges, size, 0, 0, None,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def grouped_punch(self, key, offset, length, *, expected, max_nodes, max_edges, rep='native',
                        max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Zero the in-file part of a grouped range. No physical reclamation implied."""
        _require(type(length) is int and 0 < length < 2**63, 'invalid punch')
        return self._grouped_edit(key, rep, expected, max_nodes, max_edges, None, offset, length, None,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def grouped_sparse_write(self, key, offset, data, *, expected, max_nodes, max_edges, rep='native',
                        max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Write up to 8 MiB to grouped bytes with a logical zero gap if needed.

        Use trusted local trees. max_nodes (0..32768) and max_edges (0..262144)
        bound the complete source shape check, not verification or output size.
        Empty v1 bindings are layout-neutral. No nonempty binding is converted.

        max_leaf_bytes limits full old leaf bytes read, counting repeats and
        excluding output comparisons. None leaves source leaf reads uncapped.
        max_comparisons and max_comparison_bytes independently limit output
        block hits and raw bytes compared per edit, including repeated hits.
        max_new_blocks and max_new_bytes bound new records and their raw
        payload bytes, including serialized branches. These are not I/O limits.
        None leaves that dimension uncapped. Earlier stores may precede refusal.
        max_rebuild_edges enables strict inspection and separately limits decoded
        child slots on every rebuild read, including repeats. Propagate refusals
        out of the workspace to roll back the batch. None keeps ordinary behavior.
        """
        _require(type(data) is bytes and 0 < len(data) <= 8 * 1024**2, 'invalid sparse write')
        return self._grouped_edit(key, rep, expected, max_nodes, max_edges, None, offset, len(data), data,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def stream_truncate(self, key, size, *, expected, max_nodes, max_edges, rep='native',
                        max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Resize stream bytes, zero-filling growth. See sparse write for limits."""
        _require(type(size) is int and 0 <= size < 2**63, 'invalid truncate')
        return self._bounded_edit('stream', key, rep, expected, max_nodes, max_edges, size, 0, 0, None,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def stream_punch(self, key, offset, length, *, expected, max_nodes, max_edges, rep='native',
                        max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Zero an in-file stream range without promising physical reclamation."""
        _require(type(length) is int and 0 < length < 2**63, 'invalid punch')
        return self._bounded_edit('stream', key, rep, expected, max_nodes, max_edges, None, offset, length, None,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def stream_sparse_write(self, key, offset, data, *, expected, max_nodes, max_edges, rep='native',
                        max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        """Write 1 byte through 8 MiB to stream bytes with a logical zero gap.

        Requires a trusted local stream tree or an empty binding. max_nodes
        (0..32768) and max_edges (0..262144) bound source shape inspection.
        Verify integrity separately. No layout conversion or allocation promise.

        max_leaf_bytes limits full old leaf bytes read, counting repeats and
        excluding output comparisons. None leaves source leaf reads uncapped.
        max_comparisons and max_comparison_bytes independently limit output
        block hits and raw bytes compared per edit, including repeated hits.
        max_new_blocks and max_new_bytes bound new records and their raw
        payload bytes, including serialized branches. These are not I/O limits.
        None leaves that dimension uncapped. Earlier stores may precede refusal.
        max_rebuild_edges enables strict inspection and separately limits decoded
        child slots on every rebuild read, including repeats. Propagate refusals
        out of the workspace to roll back the batch. None keeps ordinary behavior.
        """
        _require(type(data) is bytes and 0 < len(data) <= 8 * 1024**2, 'invalid sparse write')
        return self._bounded_edit('stream', key, rep, expected, max_nodes, max_edges, None, offset, len(data), data,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def _grouped_edit(self, key, rep, expected, max_nodes, max_edges, size, offset, length, data,
                      *, max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        return self._bounded_edit('grouped', key, rep, expected, max_nodes, max_edges, size, offset, length, data,
                                  max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes,
                                  max_comparisons=max_comparisons, max_comparison_bytes=max_comparison_bytes,
                                  max_new_blocks=max_new_blocks, max_new_bytes=max_new_bytes)

    def _bounded_edit(self, layout, key, rep, expected, max_nodes, max_edges, size, offset, length, data,
                      *, max_rebuild_edges=None, max_leaf_bytes=None,
                        max_comparisons=None, max_comparison_bytes=None, max_new_blocks=None, max_new_bytes=None):
        from .ozmapack_layout import _inspect_tree

        self._active()
        r = self.pack.resolve(key, rep)
        _require(type(expected) is str and expected == r.revision, 'stale revision')
        _require(r.kind == 'bytes' and r.size < 2**63, f'{layout} edit requires plain bytes')
        _require(type(offset) is int and 0 <= offset < 2**63, 'invalid offset')
        for value, cap in ((max_nodes, 32768), (max_edges, 262144)):
            _require(type(value) is int and 0 <= value <= cap, 'invalid layout limit')
        _require(self.pack.blocks is None and (self.pack.volume is None or self.pack.volume.provider is None),
                 'local package required')
        if data is not None:
            _require(offset + length < 2**63, 'invalid sparse write end')
        if max_leaf_bytes is not None:
            _require(type(max_leaf_bytes) is int and max_leaf_bytes >= 0, 'invalid sparse leaf limit')
        store = self._edit_store(max_comparisons, max_comparison_bytes, max_new_blocks, max_new_bytes)
        if max_rebuild_edges is None:
            shapes, _, _, _ = _inspect_tree(self.pack, r, max_nodes, max_edges)
        else:
            _require(type(max_rebuild_edges) is int and max_rebuild_edges >= 0, 'invalid rebuild limit')
            shapes, _, _, _ = _inspect_tree(self.pack, r, max_nodes, max_edges, strict=True)
        _require(layout in shapes, f'tree does not match {layout} layout')
        return self._sparse_tree(key, rep, r, layout, size, offset, length, data, inspected=True,
                                 max_rebuild_edges=max_rebuild_edges, max_leaf_bytes=max_leaf_bytes, store=store)

    def _paged_edit(self, key, rep, layout, expected, size, offset, length, data):
        self._active()
        r = self.pack.resolve(key, rep)
        _require(r.revision == expected, 'stale revision')
        _require(type(layout) is str and layout == 'paged' and r.kind == 'bytes',
                 'sparse edits require paged bytes')
        _require(type(offset) is int and 0 <= offset < 2**63, 'invalid offset')
        return self._sparse_tree(key, rep, r, layout, size, offset, length, data)

    def _sparse_tree(self, key, rep, r, layout, size, offset, length, data, *, inspected=False,
                     max_rebuild_edges=None, max_leaf_bytes=None, store=None):
        if store is None:
            store = self._store
        end = offset + length
        if data is not None:
            _require(end < 2**63, 'invalid sparse write end')
            size = max(r.size, end)
        elif size is None:
            size = r.size
            end = min(end, size)
        _require(size != r.size or offset < end, 'unchanged binding')
        if inspected:
            # Reject duplicate bindings or a full batch before storing blocks or a revision.
            # Keep the final check in _stage for every writer.
            self._check_binding_slot(key, rep)

        # Stream starts at a bare 64 KiB leaf. Only paged/grouped require a region.
        capacity = [CHUNK] if layout == 'stream' else [GROUP_LEAF if layout == 'grouped' else PAGE, CHUNK]
        while capacity[-1] < max(size, r.size):
            capacity.append(capacity[-1] * FANOUT)

        def height(n):
            return next(h for h, limit in enumerate(capacity) if n <= limit and (h or not n or layout == 'stream'))

        # v1 has no layout tag. Check even untouched branches, once per distinct
        # subtree, without expanding repeated zero references. Verify integrity separately.
        mismatch = 'tree does not match paged layout'
        checked = set()

        def validate(digest, n, h):
            if not h or (digest, n, h) in checked:
                return
            children = self.pack._block(digest, n, h)
            width = capacity[h - 1]
            _require(all(k == width for _, k in children[:-1]) and children[-1][1] <= width, mismatch)
            for child, count in children:
                validate(child, count, h - 1)
            checked.add((digest, n, h))

        read_branch = self.pack._block
        if max_rebuild_edges is not None:
            from .ozmapack_layout import _guard_branch

            remaining = max_rebuild_edges

            def read_branch(digest, n, h):
                nonlocal remaining
                _require(remaining > 0, 'rebuild edge limit')
                children = self.pack._block(digest, n, h, branch_guard=lambda raw:
                                            _guard_branch(raw, remaining, 'rebuild edge limit'))
                remaining -= len(children)
                return children

        old = (r.root, r.size, r.height)
        # Only the legacy paged entry points still need their own shape walk.
        if layout == 'paged' and not inspected:
            _require(r.height == height(r.size), mismatch)
            validate(*old)
        elif layout == 'grouped' and r.size:
            # _inspect_tree checked the entire tree, including the unary wrapper.
            (child, count), = read_branch(*old)
            old = (child, count, r.height - 1)
        zeros = {}

        leaf_remaining = max_leaf_bytes

        def build(h, n, pos, old):
            nonlocal leaf_remaining
            # old is a (hash, size, height) or absent. A growing tree may carry
            # the shorter old root down the left edge before reaching its level.
            touched = offset < pos + n and pos < end
            zero = not n or (old is None and not touched) or (
                data is None and offset <= pos and pos + n <= end
            )
            if zero:
                if (h, n) in zeros:
                    return zeros[h, n]
                old = None
            elif not touched and old and old[1:] == (n, h):
                return old[:2]

            if not h:
                buf = bytearray(n)
                if old:
                    if leaf_remaining is not None:
                        # Charge each reference before reading, even when shrinking
                        # or overwriting the entire leaf. Earlier stores may exist.
                        _require(old[1] <= leaf_remaining, 'sparse leaf byte limit')
                        leaf_remaining -= old[1]
                    prefix = self.pack._block(*old)[:n]
                    buf[:len(prefix)] = prefix
                if touched and not zero:
                    a, b = max(offset, pos), min(end, pos + n)
                    buf[a - pos:b - pos] = bytes(b - a) if data is None else data[a - offset:b - offset]
                pair = store(bytes(buf))
            else:
                previous = []
                if old:
                    previous = ([old] if old[2] < h else
                                [(k, count, h - 1) for k, count in read_branch(*old)])
                width = capacity[h - 1]
                children = [build(h - 1, min(width, n - start), pos + start,
                                  previous[i] if i < len(previous) else None)
                            for i, start in enumerate(range(0, n, width))]
                pair = store(None, children)
            if zero:
                zeros[h, n] = pair
            return pair

        target = height(size)
        old = old if r.size and size else None
        while old and old[2] > target:
            first, count = read_branch(*old)[0]
            old = first, count, old[2] - 1
        root = build(target, size, 0, old)
        return self._revision(key, rep, r.kind, _json(r.metadata), self._finish_tree(root, target, layout, store=store))

    def patch(self, key, offset, data, *, rep='native', expected):
        self._active()
        r = self.pack.resolve(key, rep)
        _require(r.kind != 'org.ozma.frame/1', 'replace framed content through the codec')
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
        _object(self.text)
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
