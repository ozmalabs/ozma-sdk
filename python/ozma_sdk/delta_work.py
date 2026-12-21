# SPDX-License-Identifier: MIT
"""Trusted queue adapter. Handler selection and credentials stay on the worker."""

import json


class Work:
    def __init__(self, projects, queue):
        self.projects, self.queue = projects, queue

    def enqueue(self, actor, key, baseline, node, reference):
        plan = self.projects.changes.read(actor, key, point=baseline)
        capability = plan['value']['plan']['nodes'][node]['capability']
        attempt = self.projects.realize(actor, key, baseline, node, reference)
        self.queue.enqueue(
            attempt,
            actor,
            capability,
            {'project': key, 'baseline': baseline, 'node': node, 'reference': reference},
        )
        return attempt

    def run(self, actor, handlers, ttl_ns):
        claim = self.queue.claim(actor, ttl_ns)
        if claim is None:
            return None
        try:
            handler, pinned, reference = self._prepare(actor, handlers, claim)
        except Exception:
            self.queue.hold(claim['attempt'], claim['token'])
            raise
        attempt = claim['attempt']
        self.queue.start(attempt, claim['token'])
        result = handler(attempt, pinned, reference)
        self.queue.finish(attempt, claim['token'], result)
        return attempt

    def _prepare(self, actor, handlers, claim):
        attempt = claim['attempt']
        capability = claim['capability']
        handler = handlers[capability]
        if not callable(handler):
            raise TypeError('invalid work handler')
        changes = self.projects.changes
        with changes._transaction(write=False) as db:
            row = db.execute(
                'SELECT ref FROM project_attempts JOIN delta_ledger USING(point) WHERE point=?', (attempt,)
            ).fetchone()
            if row is None:
                raise ValueError('unknown work order')
            ref = json.loads(row[0])
            spec, pinned, _ = self.projects._ready(
                db, actor, ref['project'], ref['baseline'], ref['node'], 'realize'
            )
            changes._allow(actor, 'reference', ref['reference'])
            changes._allow(actor, 'capability', capability)
            if actor != ref['actor'] or capability != spec['capability'] or pinned['point'] != ref['request']:
                raise PermissionError('work assignment mismatch')
        return handler, pinned, ref['reference']
