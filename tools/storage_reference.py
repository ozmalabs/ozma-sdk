# SPDX-License-Identifier: MIT
"""Offline storage semantics model. No durability or provider qualification."""


from uuid import uuid4


class Refused(ValueError):
    """A typed reference-model failure."""


class Collection:
    def __init__(self, authorize, authority_epoch):
        self.authorize = authorize
        self.authority_epoch = authority_epoch
        self.heads = {}
        self.values = {}
        self.receipts = {}
        self.handles = {}
        self.cursors = {}

    def check(self, caller, operation, item):
        if self.authorize(caller, operation, item) is not True:
            raise Refused('denied')

    def commit(self, caller, request_id, item, expected, value, *, media_type='text/plain',
               encoding='base64', quota=False):
        """Use canonical representation bytes after validation and decoding."""
        self.check(caller, 'commit', item)
        key = caller, request_id
        content = item, expected, media_type, encoding, value
        if key in self.receipts:
            original, outcome = self.receipts[key]
            if content != original:
                raise Refused('conflict')
            return outcome
        if expected != self.heads.get(item):
            outcome = 'stale_revision', None
        elif quota:
            outcome = 'quota', None
        else:
            revision = str(len(self.values) + 1)
            self.values[item, revision] = media_type, value
            self.heads[item] = revision
            outcome = 'committed', revision
        self.receipts[key] = content, outcome
        return outcome

    def receipt(self, caller, request_id):
        self.check(caller, 'lookup', None)
        if (caller, request_id) not in self.receipts:
            raise Refused('not_found')
        content, outcome = self.receipts[caller, request_id]
        self.check(caller, 'lookup', content[0])
        return outcome

    def open(self, caller, item, *, revision=None):
        self.check(caller, 'open', item)
        initial = revision if revision is not None else self.heads.get(item)
        if (item, initial) not in self.values:
            raise Refused('unavailable')
        handle = len(self.handles) + 1
        self.handles[handle] = caller, item, revision
        return handle, initial

    def read(self, caller, handle):
        owner, item, pinned = self.handles.get(handle, (None, None, None))
        if owner != caller:
            raise Refused('denied')
        self.check(caller, 'read', item)
        revision = pinned if pinned is not None else self.heads[item]
        return revision, self.values[item, revision][1]

    def page(self, caller, media_type, *, cursor=None):
        self.check(caller, 'search', None)
        context = caller, media_type, self.authority_epoch(caller)
        if cursor is None:
            rows = tuple((item, revision) for item, revision in sorted(self.heads.items())
                         if self.authorize(caller, 'read', item) is True
                         and (media_type is None or self.values[item, revision][0] == media_type))
        else:
            previous, rows = self.cursors.get(cursor, (None, ()))
            if previous != context or any(self.authorize(caller, 'read', item) is not True
                                           for item, _ in rows):
                raise Refused('cursor_invalid')
        next_cursor = None
        if len(rows) > 1:
            next_cursor = uuid4().hex
            self.cursors[next_cursor] = context, rows[1:]
        return rows[:1], next_cursor


def exclude_members(snapshot, can_query_membership, lookup, *, enumeration_complete):
    # Authorization is a decision, not a truthy flag. Refuse malformed values
    # before consulting the membership provider.
    if not isinstance(can_query_membership, bool) or can_query_membership is not True:
        return {'status': 'denied'}
    hits = []
    complete = (enumeration_complete
                if isinstance(enumeration_complete, bool) or enumeration_complete is None
                else False)
    for revision in snapshot:
        member = lookup(revision)
        if member is None:
            complete = False
        elif member is False:
            hits.append(revision)
        elif member is not True:
            # Only explicit booleans are evidence. Malformed observations do
            # not establish membership, exclusion, or a complete result.
            complete = False
    return {'hits': hits, 'complete': complete}
