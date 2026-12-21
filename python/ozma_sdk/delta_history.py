# SPDX-License-Identifier: MIT
"""Metadata-only workflow publication and point-in-time ledger summaries."""

from collections import Counter


def project_run(worker, ledger, *, parents=()):
    last = None
    for seq, event in enumerate(worker.status()['audit'], 1):
        ref = {'sequence': seq, 'node': event['node'], 'status': event['status'], 'digest': worker.digest}
        last = ledger.append(worker.scope, 'workflow-transition/1', ref, parents=[last] if last else parents)
    return last


def counts(ledger, through, *, scopes=None):
    """Inclusive snapshot in ledger append order. Filter by authorized scopes at the host."""
    result = Counter()
    cursor = None
    while page := ledger.feed(after=cursor, limit=500):
        for row in page:
            cursor = row['point']
            if row['kind'] in ('structured-review/1', 'workflow-transition/1') and (
                scopes is None or row['scope'] in scopes
            ):
                result[(row['scope'], row['kind'], row['ref']['status'])] += 1
            if cursor == through:
                return dict(result)
    raise ValueError('unknown historical point')
