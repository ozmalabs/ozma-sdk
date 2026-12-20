# SPDX-License-Identifier: MIT
"""Single-host OzmaDS object authority with bucket-scoped visibility policies."""

import hashlib
import json
import re
import sqlite3
import time
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from .ozmafs import PinnedFile

MAX_BODY = 16 * 1024**2
STRONG = 'read-after-write'
EVENTUAL = 'eventual'


@dataclass(frozen=True)
class Approval:
    """A trusted verifier's positive decision, with a scoped evidence reference."""

    method: str
    claim: str
    evidence: str
    model: str | None = None

    def __post_init__(self):
        if not all(isinstance(s, str) and s.strip() for s in (self.method, self.claim, self.evidence)):
            raise ValueError('expected verification method, claim and evidence reference')
        if self.model is not None and (not isinstance(self.model, str) or not self.model.strip()):
            raise ValueError('invalid model')


@dataclass(frozen=True)
class Contract:
    """Persisted requirements for an evidence-bearing admission decision."""

    rule: str
    model: str
    claim: str
    methods: tuple[str, ...]

    def __post_init__(self):
        if (
            not isinstance(self.methods, tuple)
            or not self.methods
            or not all(
                isinstance(s, str) and s.strip() for s in (self.rule, self.model, self.claim, *self.methods)
            )
        ):
            raise ValueError('expected rule, model, claim and allowed verification methods')

    def accepts(self, decision):
        return (
            isinstance(decision, Approval)
            and decision.model == self.model
            and decision.claim == self.claim
            and decision.method in self.methods
        )


class ObjectError(ValueError):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status
        super().__init__(code)


def _key(key):
    if not isinstance(key, str) or not 1 <= len(key.encode()) <= 1024 or any(ord(c) < 32 for c in key):
        raise ObjectError('InvalidObjectName')


class Objects:
    def __init__(self, path, *, clock=time.time_ns, validators=None):
        self.path = Path(path).absolute()
        self.clock = clock
        self.validators = MappingProxyType(dict(validators or {}))
        with closing(self._connect()) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS object_identity(singleton INTEGER PRIMARY KEY CHECK(singleton=1), id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS buckets(name TEXT PRIMARY KEY, mode TEXT NOT NULL, lag INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS revisions(
                    seq INTEGER PRIMARY KEY, bucket TEXT NOT NULL, key TEXT NOT NULL,
                    written INTEGER NOT NULL, visible INTEGER NOT NULL,
                    body BLOB, etag TEXT, content_type TEXT);
                CREATE INDEX IF NOT EXISTS object_lookup ON revisions(bucket,key,seq);
                CREATE TABLE IF NOT EXISTS object_batches(first_seq INTEGER PRIMARY KEY, last_seq INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS object_rules(bucket TEXT PRIMARY KEY, rule TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS object_contracts(
                    bucket TEXT PRIMARY KEY, model TEXT NOT NULL, claim TEXT NOT NULL, methods TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS object_approvals(
                    seq INTEGER PRIMARY KEY, bucket TEXT NOT NULL, rule TEXT NOT NULL, base INTEGER NOT NULL,
                    method TEXT NOT NULL, claim TEXT NOT NULL, evidence TEXT NOT NULL);
            """)
            with db:
                db.execute('INSERT OR IGNORE INTO object_identity VALUES (1,?)', (uuid.uuid4().urn,))
            self.identity = db.execute('SELECT id FROM object_identity WHERE singleton=1').fetchone()[0]

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def create(self, bucket, *, mode=STRONG, lag_ms=0, rule=None):
        contract = rule if isinstance(rule, Contract) else None
        if contract:
            rule = contract.rule
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,61}[a-z0-9]', bucket):
            raise ObjectError('InvalidBucketName')
        if (
            mode not in (STRONG, EVENTUAL)
            or type(lag_ms) is not int
            or not 0 <= lag_ms <= 86400000
            or (mode == STRONG and lag_ms)
        ):
            raise ObjectError('InvalidArgument')
        with closing(self._connect()) as db, db:
            created = db.execute(
                'INSERT OR IGNORE INTO buckets VALUES (?,?,?)', (bucket, mode, lag_ms)
            ).rowcount
            if rule is not None:
                if (
                    mode != STRONG
                    or not isinstance(rule, str)
                    or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,160}', rule)
                    or not callable(self.validators.get(rule))
                ):
                    raise ObjectError('ValidationUnavailable', 503)
                if created:
                    db.execute('INSERT INTO object_rules VALUES (?,?)', (bucket, rule))
                    if contract:
                        db.execute(
                            'INSERT INTO object_contracts VALUES (?,?,?,?)',
                            (bucket, contract.model, contract.claim, json.dumps(contract.methods)),
                        )
                elif self._rule(db, bucket) != rule or self._contract(db, bucket, rule) != contract:
                    raise ObjectError('BucketAlreadyExists', 409)
            if self._policy(db, bucket) != (mode, lag_ms):
                raise ObjectError('BucketAlreadyExists', 409)

    @staticmethod
    def _policy(db, bucket):
        row = db.execute('SELECT mode,lag FROM buckets WHERE name=?', (bucket,)).fetchone()
        if row is None:
            raise ObjectError('NoSuchBucket', 404)
        return tuple(row)

    def policy(self, bucket):
        with closing(self._connect()) as db:
            return self._policy(db, bucket)

    @staticmethod
    def _rule(db, bucket):
        row = db.execute('SELECT rule FROM object_rules WHERE bucket=?', (bucket,)).fetchone()
        return row[0] if row else None

    def validation_rule(self, bucket):
        with closing(self._connect()) as db:
            self._policy(db, bucket)
            return self._rule(db, bucket)

    @staticmethod
    def _contract(db, bucket, rule):
        row = db.execute(
            'SELECT model,claim,methods FROM object_contracts WHERE bucket=?', (bucket,)
        ).fetchone()
        return Contract(rule, row[0], row[1], tuple(json.loads(row[2]))) if row else None

    def contract(self, bucket):
        with closing(self._connect()) as db:
            self._policy(db, bucket)
            return self._contract(db, bucket, self._rule(db, bucket))

    def _validate(self, bucket, edits, expected=None):
        rule = self.validation_rule(bucket)
        if rule is None:
            return None
        validator = self.validators.get(rule)
        if not callable(validator):
            raise ObjectError('ValidationUnavailable', 503)
        snapshot = self.snapshot(bucket)
        if expected is not None and snapshot.frontier != expected:
            raise ObjectError('PreconditionFailed', 412)
        candidate = {key: body for _, key, body, _, _ in snapshot.entries}
        for key, (body, _) in edits.items():
            if body is None:
                candidate.pop(key, None)
            else:
                candidate[key] = body
        if len(candidate) > 4096 or sum(map(len, candidate.values())) > 64 * 1024**2:
            raise ObjectError('SnapshotTooLarge', 413)
        try:
            passed = validator(MappingProxyType(candidate))
        except Exception as exc:
            raise ObjectError('ValidationUnavailable', 503) from exc
        if passed is not True and not isinstance(passed, Approval):
            raise ObjectError('ValidationFailed', 422)
        contract = self.contract(bucket)
        if contract and not contract.accepts(passed):
            raise ObjectError('EvidenceMismatch', 422)
        return rule, snapshot.frontier, passed

    def _check_validation(self, db, bucket, checked):
        rule = self._rule(db, bucket)
        if rule is None and checked is None:
            return
        head = db.execute('SELECT coalesce(max(seq),0) FROM revisions WHERE bucket=?', (bucket,)).fetchone()[
            0
        ]
        if checked is None or checked[:2] != (rule, head):
            raise ObjectError('PreconditionFailed', 412)
        contract = self._contract(db, bucket, rule)
        if contract and not contract.accepts(checked[2]):
            raise ObjectError('EvidenceMismatch', 422)

    @staticmethod
    def _record(db, bucket, seq, checked):
        if checked and isinstance(checked[2], Approval):
            rule, base, decision = checked
            db.execute(
                'INSERT INTO object_approvals VALUES (?,?,?,?,?,?,?)',
                (seq, bucket, rule, base, decision.method, decision.claim, decision.evidence),
            )

    def approval(self, bucket, at):
        with closing(self._connect()) as db:
            row = db.execute(
                'SELECT * FROM object_approvals WHERE bucket=? AND seq=?', (bucket, at)
            ).fetchone()
            if row is None:
                return None
            contract = self._contract(db, bucket, row['rule'])
            return {**dict(row), 'model': contract.model if contract else None}

    def put(self, bucket, key, body, content_type='application/octet-stream', **conditions):
        if type(body) is not bytes or len(body) > MAX_BODY:
            raise ObjectError('EntityTooLarge', 413)
        if not isinstance(content_type, str) or not re.fullmatch(r'[ -~]{1,255}', content_type):
            raise ObjectError('InvalidArgument')
        return self._write(bucket, key, body, content_type, **conditions)

    def delete(self, bucket, key, **conditions):
        return self._write(bucket, key, None, None, **conditions)

    def _write(self, bucket, key, body, content_type, *, if_match=None, if_none_match=None):
        _key(key)
        if if_none_match not in (None, '*') or (if_match is not None and if_none_match is not None):
            raise ObjectError('InvalidArgument')
        checked = self._validate(bucket, {key: (body, content_type)})
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self._check_validation(db, bucket, checked)
            mode, lag = self._policy(db, bucket)
            row = db.execute(
                'SELECT etag FROM revisions WHERE bucket=? AND key=? ORDER BY seq DESC LIMIT 1', (bucket, key)
            ).fetchone()
            current = row[0] if row else None
            if (if_none_match and current is not None) or (
                if_match is not None and (current is None or if_match not in ('*', current))
            ):
                raise ObjectError('PreconditionFailed', 412)
            now = self.clock()
            visible = 0 if mode == STRONG else now + lag * 1_000_000
            etag = None if body is None else '"' + hashlib.sha256(body).hexdigest() + '"'
            seq = db.execute(
                'INSERT INTO revisions(bucket,key,written,visible,body,etag,content_type) VALUES (?,?,?,?,?,?,?)',
                (bucket, key, now, visible, body, etag, content_type),
            ).lastrowid
            self._record(db, bucket, seq, checked)
            return {'revision': seq, 'etag': etag, 'mode': mode, 'visible_ns': visible}

    def get(self, bucket, key):
        _key(key)
        with closing(self._connect()) as db:
            self._policy(db, bucket)
            row = db.execute(
                'SELECT * FROM revisions WHERE bucket=? AND key=? AND visible<=? ORDER BY seq DESC LIMIT 1',
                (bucket, key, self.clock()),
            ).fetchone()
            if row is None or row['body'] is None:
                raise ObjectError('NoSuchKey', 404)
            return dict(row)

    def pinned(self, bucket, key):
        item = self.get(bucket, key)
        return PinnedFile.from_bytes(f'{self.identity}:{bucket}:{item["seq"]}', item['body'])

    def snapshot(self, bucket, *, require=STRONG, at=None):
        """Capture one coherent visible bucket view, including tombstones in the frontier."""
        from .ozmafs_objects import BucketSnapshot

        with closing(self._connect()) as db:
            db.execute('BEGIN')
            mode, lag = self._policy(db, bucket)
            if require not in (STRONG, EVENTUAL) or (require == STRONG and mode != STRONG):
                raise ObjectError('ConsistencyUnavailable', 409)
            if at is not None:
                if mode != STRONG or type(at) is not int or at < 0:
                    raise ObjectError('InvalidSnapshot')
                if at and (
                    not db.execute(
                        'SELECT 1 FROM revisions WHERE bucket=? AND seq=?', (bucket, at)
                    ).fetchone()
                    or db.execute(
                        'SELECT 1 FROM object_batches WHERE first_seq<=? AND last_seq>?', (at, at)
                    ).fetchone()
                ):
                    raise ObjectError('InvalidSnapshot')
            now = self.clock()
            cursor = db.execute(
                """SELECT seq,key,body,content_type,etag FROM revisions WHERE seq IN (
                    SELECT max(seq) FROM revisions WHERE bucket=? AND visible<=? AND seq<=? GROUP BY key
                ) ORDER BY key""",
                (bucket, now, at if at is not None else 2**63 - 1),
            )
            entries = []
            total = frontier = 0
            for row in cursor:
                frontier = max(frontier, row['seq'])
                if row['body'] is None:
                    continue
                total += len(row['body'])
                if total > 64 * 1024**2 or len(entries) >= 4096:
                    raise ObjectError('SnapshotTooLarge', 413)
                entries.append(tuple(row))
            return BucketSnapshot(self.identity, bucket, mode, lag, frontier, tuple(entries))

    def put_batch(self, bucket, edits, *, expected):
        """Publish key -> (body, content_type) as one strong bucket generation."""
        edits = {k: (body, mime) for k, (body, mime) in edits.items()}
        for key, (body, content_type) in edits.items():
            _key(key)
            if (
                type(body) is not bytes
                or len(body) > MAX_BODY
                or not isinstance(content_type, str)
                or not re.fullmatch(r'[ -~]{1,255}', content_type)
            ):
                raise ObjectError('InvalidArgument')
        checked = self._validate(bucket, edits, expected)
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self._check_validation(db, bucket, checked)
            if self._policy(db, bucket)[0] != STRONG:
                raise ObjectError('ConsistencyUnavailable', 409)
            head = db.execute(
                'SELECT coalesce(max(seq),0) FROM revisions WHERE bucket=?', (bucket,)
            ).fetchone()[0]
            if type(expected) is not int or head != expected:
                raise ObjectError('PreconditionFailed', 412)
            first = None
            now = self.clock()
            for key, (body, content_type) in sorted(edits.items()):
                tag = '"' + hashlib.sha256(body).hexdigest() + '"'
                head = db.execute(
                    'INSERT INTO revisions(bucket,key,written,visible,body,etag,content_type) VALUES (?,?,?,0,?,?,?)',
                    (bucket, key, now, body, tag, content_type),
                ).lastrowid
                first = first or head
            if first and first != head:
                db.execute('INSERT INTO object_batches VALUES (?,?)', (first, head))
            if first:
                self._record(db, bucket, head, checked)
            return head

    def list(self, bucket, *, prefix='', after='', limit=1000, delimiter=''):
        if type(limit) is not int or not 1 <= limit <= 1000 or delimiter not in ('', '/'):
            raise ObjectError('InvalidArgument')
        with closing(self._connect()) as db:
            self._policy(db, bucket)
            cursor = db.execute(
                """SELECT key,etag,written,length(body) AS size FROM revisions WHERE seq IN (
                  SELECT max(seq) FROM revisions WHERE bucket=? AND visible<=? AND key>?
                  AND substr(key,1,length(?))=? GROUP BY key
                ) AND body IS NOT NULL ORDER BY key""",
                (bucket, self.clock(), after, prefix, prefix),
            )
            rows = []
            for row in cursor:
                key = row['key']
                if delimiter and delimiter in key[len(prefix) :]:
                    group = key[: key.index(delimiter, len(prefix)) + 1]
                    if group <= after or (rows and rows[-1]['key'] == group):
                        continue
                    rows.append({'key': group, 'group': True})
                else:
                    rows.append(dict(row))
                if len(rows) > limit:
                    break
            return rows[:limit], len(rows) > limit
