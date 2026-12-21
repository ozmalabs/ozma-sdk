# SPDX-License-Identifier: MIT
"""Run with PYTHONPATH=python python3 examples/coauthor/meta_change.py."""

import tempfile
from pathlib import Path

from ozma_sdk.ozma_delta import Ledger, MetaChanges


def demo(root):
    ledger = Ledger(root / 'changes.db')
    code = ledger.append('code', 'revision', 'project@5')
    doc = ledger.append('brief', 'amendment', 42)
    plan = ledger.append('deployment', 'plan', 'approved-artifact-17')
    observations = set()
    roles = {'propose': 'author', 'review': 'reviewer', 'record': 'operator'}

    def authorize(actor, action, scope, key):
        return actor in roles.values() and (action in ('reference', 'read') or roles.get(action) == actor)

    reviews = MetaChanges(
        ledger, 'team', authorize=authorize, verify=lambda a, l, p: (a, l, p) in observations
    )
    pr = reviews.propose('author', 'PR-42', 'Update code and brief', [code, doc])
    mr = reviews.propose('author', 'MR-18', 'Deploy with updated brief', [plan, doc])
    release = reviews.propose('author', 'release-7', 'Roll up the two requests', [pr, mr])
    approval = reviews.review('reviewer', release, True)
    evidence = {}
    for leaf in reviews.inspect('operator', 'release-7')['leaves']:
        # Fixture only: replace with independently verified provider observations.
        point = ledger.append('fixture', 'observed', {'leaf': leaf}, parents=[approval])
        observations.add((approval, leaf, point))
        evidence[leaf] = point
    reviews.applied('operator', approval, evidence)
    return reviews.inspect('reviewer', 'release-7')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        result = demo(Path(tmp))
        print(
            result['status'], len(result['members']), 'requests,', len(result['leaves']), 'distinct changes'
        )
