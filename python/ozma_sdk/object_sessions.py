# SPDX-License-Identifier: MIT
"""OzmaDelta private working copies bound to a live OzmaDS bucket."""

import base64
import hashlib
import shutil

from .object_copies import views
from .ozmads_objects import MAX_BODY
from .ozmafs_sessions import Sessions, View


def _state(snapshot):
    return {
        row['path']: {k: row[k] for k in ('key', 'revision', 'etag', 'contentType', 'size')}
        for row in snapshot.manifest()['objects']
    }


class BucketSessions(Sessions):
    """Only existing object bodies are editable. S3 remains a concurrent writer."""

    def __init__(self, objects, bucket):
        self.bucket = bucket
        self.objects = objects
        self.scope = f'{objects.identity}:{bucket}'
        self.recipe = 'object-bodies/1'
        self.codecs = views()
        super().__init__(
            self.recipe,
            self,
            {name: self._adapt(view) for name, view in self.codecs.items()},
            editable=('body',),
        )

    def _adapt(self, view):
        def bodies(state):
            from contextlib import closing

            with closing(self.objects._connect()) as db:
                db.execute('BEGIN')
                result = {}
                for name, row in state.items():
                    item = db.execute(
                        'SELECT body FROM revisions WHERE bucket=? AND key=? AND seq=?',
                        (self.bucket, row['key'], row['revision']),
                    ).fetchone()
                    if item is None:
                        raise ValueError('object revision unavailable')
                    result[name] = item[0]
                return result

        def export(path, state):
            return view.export(path, bodies(state))

        def read(path, state, metadata):
            return view.read(path, bodies(state), metadata)

        return View(view.filename, export, read)

    def init(self, root):
        self.objects.snapshot(self.bucket)
        root.mkdir(mode=0o700)
        try:
            (root / 'scope').write_text(self.scope)
            (root / 'sessions').mkdir()
        except BaseException:
            shutil.rmtree(root)
            raise

    def _check(self, path):
        if (path.parent / 'scope').read_text() != self.scope:
            raise ValueError('wrong bucket authority')

    def current(self, path):
        self._check(path)
        snapshot = self.objects.snapshot(self.bucket)
        return snapshot.frontier, _state(snapshot)

    def at(self, path, generation):
        self._check(path)
        return _state(self.objects.snapshot(self.bucket, at=generation))

    def pinned_views(self, root, generation=None):
        self._check(root / 'authority.db')
        return self.objects.snapshot(self.bucket, at=generation).views()

    def propose(self, generation, base, edited, source):
        if set(base) != set(edited):
            raise ValueError('object membership changed')
        changes = {}
        for name, body in edited.items():
            if not isinstance(body, bytes) or len(body) > MAX_BODY:
                raise ValueError('invalid object body')
            if base[name]['etag'] != '"' + hashlib.sha256(body).hexdigest() + '"':
                changes[name] = base64.b64encode(body).decode('ascii')
        return {'generation': generation, 'base': base, 'source': source, 'changes': changes}

    def publish(self, path, proposals, *, preview=False, expected_generation=None):
        generation, state = self.current(path)
        if expected_generation is not None and generation != expected_generation:
            raise ValueError('bucket advanced; preview again')
        current = {row['key']: row for row in state.values()}
        edits = {}
        for proposal in proposals:
            base = self.at(path, proposal['generation'])
            if base != proposal['base'] or proposal['source'] not in self.codecs:
                raise ValueError('wrong bucket base or source')
            for name, encoded in proposal['changes'].items():
                key = base[name]['key']
                body = base64.b64decode(encoded, validate=True)
                tag = '"' + hashlib.sha256(body).hexdigest() + '"'
                row = current.get(key)
                if row is None or (row['revision'] != base[name]['revision'] and row['etag'] != tag):
                    raise ValueError(f'object conflict: {key}')
                if key in edits and edits[key][0] != body:
                    raise ValueError(f'competing edits: {key}')
                if row['etag'] != tag:
                    edits[key] = body, row['contentType']
                    row.update(etag=tag, revision=None, size=len(body))
        if sum(len(edits[k][0]) if k in edits else row['size'] for k, row in current.items()) > 64 * 1024**2:
            raise ValueError('bucket would exceed snapshot budget')
        if not preview:
            generation = self.objects.put_batch(self.bucket, edits, expected=generation)
            state = self.at(path, generation)
        return generation, state
