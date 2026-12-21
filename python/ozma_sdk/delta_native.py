# SPDX-License-Identifier: MIT
"""Content-addressed change points for committed OzmaFS and OzmaDS revisions."""

import hashlib

from . import change_ir
from .delta_ledger import _json


def publish_snapshots(ledger, store, path, *, scope, parents=()):
    points = []
    for generation, state in store.history(path):
        if generation != len(points):
            raise ValueError('missing retained generation')
        digest = hashlib.sha256(_json(state).encode()).hexdigest()
        points.append(
            ledger.append(
                scope,
                'ozmafs-generation/1',
                {'generation': generation, 'digest': digest},
                parents=points[-1:] or parents,
            )
        )
    return points


def publish_code(ledger, graph, *, scope, parents=()):
    return ledger.ingest(change_ir.from_code(graph, scope=scope), parents=parents)
