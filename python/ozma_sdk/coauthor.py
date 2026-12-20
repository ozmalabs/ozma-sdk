# SPDX-License-Identifier: MIT
"""OzmaDelta single-coordinator text collaboration. Offsets count Unicode code points."""

import json
import secrets
import sqlite3
import time
from contextlib import closing
from threading import RLock

from . import discussion, text_edits


class Conflict(ValueError):
    """A client must refresh its selection or review decision."""


_shift = text_edits.shift


class Document:
    """One shared instance per database. The host authenticates actors before join."""

    def __init__(self, path, text='', *, tracking=False, validate=None, clock=time.monotonic, ttl=30):
        self.path, self.clock, self.ttl = path, clock, ttl
        self.lock, self.people = RLock(), {}
        self.validate = validate
        if type(text) is not str or type(tracking) is not bool or ttl <= 0:
            raise ValueError('invalid document configuration')
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS coauthor(id INTEGER PRIMARY KEY, state TEXT NOT NULL)')
            initial = {
                'text': text,
                'revision': 0,
                'tracking': tracking,
                'changes': [],
                'gated': validate is not None,
            }
            db.execute('INSERT OR IGNORE INTO coauthor VALUES (1,?)', (json.dumps(initial),))
            state = self._load(db)
            if state['tracking'] != tracking or state['gated'] != (validate is not None):
                raise ValueError('document policy mismatch')

    @staticmethod
    def _load(db):
        return json.loads(db.execute('SELECT state FROM coauthor WHERE id=1').fetchone()[0])

    def join(self, name, *, edit=True, review=False):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
            raise ValueError('expected a display name')
        with self.lock:
            self._expire()
            name = name.strip()
            if any(p['name'] == name for p in self.people.values()):
                raise Conflict('display name already active')
            token = secrets.token_urlsafe(32)
            self.people[token] = {
                'name': name,
                'edit': edit,
                'review': review,
                'start': 0,
                'end': 0,
                'seen': self.clock(),
            }
            return token

    def _expire(self):
        now = self.clock()
        self.people = {k: p for k, p in self.people.items() if now - p['seen'] < self.ttl}

    def leave(self, token):
        with self.lock:
            self.people.pop(token, None)
            return {}

    def state(self, token):
        return self._request(token, 'state')

    def presence(self, token, revision, start, end):
        return self._request(token, 'presence', revision, start, end)

    def edit(self, token, revision, start, end, after, track=True):
        return self._request(token, 'edit', revision, start, end, after, track)

    def review(self, token, revision, id, decision):
        return self.review_many(token, revision, [id], decision)

    def review_many(self, token, revision, ids, decision):
        return self._request(token, 'review', revision, ids=ids, decision=decision)

    def splice(self, token, revision, start, end, before, after, track=True):
        """Retry a range edit from a historical revision only across disjoint changes."""
        if type(before) is not str:
            raise ValueError('expected original text')
        return self._request(token, 'edit', revision, start, end, after, track, before=before)

    def comment(self, token, revision, start, end, body):
        return self._request(token, 'comment', revision, start, end, body=body)

    def reply(self, token, revision, thread_id, body):
        return self._request(token, 'reply', revision, thread_id=thread_id, body=body)

    def resolve(self, token, revision, thread_id, resolved):
        return self._request(token, 'resolve', revision, thread_id=thread_id, resolved=resolved)

    def _request(
        self,
        token,
        action,
        revision=None,
        start=None,
        end=None,
        after=None,
        track=None,
        ids=None,
        decision=None,
        before=None,
        body=None,
        thread_id=None,
        resolved=None,
    ):
        with self.lock, closing(sqlite3.connect(self.path)) as db, db:
            self._expire()
            if token not in self.people:
                raise PermissionError('session expired; join again')
            actor = self.people[token]
            actor['seen'] = self.clock()
            writing = action not in ('state', 'presence')
            if writing:
                db.execute('BEGIN IMMEDIATE')
            state = self._load(db)
            state.setdefault('threads', [])
            state.setdefault('sequence', 0)
            applied = []
            text, changes = state['text'], state['changes']
            base, original = revision, [start, end]
            if before is not None:
                try:
                    start, end = text_edits.rebase(state, revision, start, end, before, _shift)
                except ValueError as exc:
                    raise Conflict('changed passage; review your local draft') from exc
                revision = state['revision']
            if action != 'state' and (type(revision) is not int or revision != state['revision']):
                raise Conflict('document changed; reselect the passage')
            if action in ('presence', 'edit', 'comment') and not (
                type(start) is int and type(end) is int and 0 <= start <= end <= len(text)
            ):
                raise ValueError('invalid selection')
            if action == 'presence':
                actor.update(start=start, end=end)
            if action in ('comment', 'reply', 'resolve'):
                if not (actor['edit'] or actor['review']):
                    raise PermissionError('discussion permission required')
                if action == 'comment':
                    discussion.comment(state, actor['name'], start, end, body)
                elif action == 'reply':
                    discussion.reply(state, actor['name'], thread_id, body)
                else:
                    discussion.resolve(state, actor['name'], thread_id, resolved)
            if action == 'edit':
                if not actor['edit'] or (state['tracking'] and track is not True):
                    raise PermissionError('edit requires permission and applicable tracking')
                if type(track) is not bool or type(after) is not str or text[start:end] == after:
                    raise ValueError('expected changed text')
                after.encode('utf-8')
                change = {
                    'id': len(changes) + 1,
                    'author': actor['name'],
                    'start': start,
                    'end': end,
                    'before': text[start:end],
                    'after': after,
                    'status': 'pending' if track else 'applied',
                    'base': base,
                    'original': original,
                    'created_ns': time.time_ns(),
                    'reviewer': None,
                }
                changes.append(change)
                if not track:
                    self._apply(state, change)
                    applied.append(change)
            if action == 'review':
                if not actor['review']:
                    raise PermissionError('review permission required')
                if (
                    not isinstance(ids, list)
                    or not ids
                    or decision not in ('accepted', 'rejected')
                    or any(type(i) is not int or not 1 <= i <= len(changes) for i in ids)
                    or len(set(ids)) != len(ids)
                ):
                    raise ValueError('invalid review')
                for i in ids:
                    change = changes[i - 1]
                    if change['status'] != 'pending' and not (
                        change['status'] == 'conflicted' and decision == 'rejected'
                    ):
                        raise Conflict('change already decided or requires a new selection')
                    change.update(status=decision, reviewer=actor['name'], reviewed_ns=time.time_ns())
                    if decision == 'accepted':
                        self._apply(state, change)
                        applied.append(change)
            if writing:
                if applied and self.validate is not None and self.validate(state['text']) is not True:
                    raise ValueError('document contract rejected the change')
                state['sequence'] += 1
                db.execute('UPDATE coauthor SET state=? WHERE id=1', (json.dumps(state),))
                db.commit()
                for change in applied:
                    a, b, n = change['start'], change['end'], len(change['after'])
                    for person in self.people.values():
                        pos = _shift(person['start'], person['end'], a, b, n)
                        person['start'], person['end'] = pos or (a + n, a + n)
            state.pop('gated')
            state['people'] = [
                {'name': p['name'], 'start': p['start'], 'end': p['end'], 'me': k == token}
                for k, p in self.people.items()
            ]
            return state

    def _apply(self, state, change):
        a, b, after = change['start'], change['end'], change['after']
        text = state['text']
        if text[a:b] != change['before']:
            raise Conflict('target text changed')
        candidate = text[:a] + after + text[b:]
        state['text'] = candidate
        state['revision'] += 1
        change['applied_revision'] = state['revision']
        discussion.reanchor(state, change, _shift)
        for other in state['changes']:
            if other['status'] == 'pending':
                pos = _shift(other['start'], other['end'], a, b, len(after))
                if pos is None:
                    other.update(status='conflicted', conflict_with=change['id'])
                else:
                    other['start'], other['end'] = pos
