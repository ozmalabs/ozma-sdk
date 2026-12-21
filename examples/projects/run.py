# SPDX-License-Identifier: MIT
"""Represent the OzmaDelta implementation DAG as reviewable requested changes."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.ozma_delta import Changes, Ledger, MetaChanges, Projects


def run(root):
    ledger = Ledger(root / 'ledger')

    def allowed(actor, action, scope, key):
        return actor in ('host', 'reviewer', 'luna', 'operator')

    changes = Changes(ledger, 'sdk', authorize=allowed, admit=lambda *_: True)
    changes.create('host', 'rules', 'policy', {'reviewers': ['reviewer'], 'quorum': 1})
    projects = Projects(changes, verify=lambda *_: False)
    nodes = {}
    for name, parents, assignee in [
        ('coverage', [], 'operator'),
        ('model', [], 'operator'),
        ('difference', [], 'luna'),
        ('planning', [], 'luna'),
        ('views', ['planning'], 'luna'),
        ('recursion', ['coverage', 'model', 'difference'], 'operator'),
        ('capacity', ['coverage', 'planning'], 'operator'),
        ('projects', ['recursion', 'planning'], 'operator'),
        ('integration', ['projects', 'views', 'capacity'], 'operator'),
        ('review', ['integration'], 'luna'),
        ('release', ['review'], 'operator'),
    ]:
        changes.create(
            'host', name, 'request', {'outcome': name, 'contract': 'sdk-check:' + name}, policy='rules'
        )
        nodes[name] = {'parents': parents, 'duration': 1, 'assignee': assignee, 'capability': 'development'}
    value = projects.baseline('host', {'title': 'OzmaDelta implementation', 'nodes': nodes})
    base = changes.create('host', 'sdk-project', 'project', value, policy='rules')
    nodes['release']['duration'] = 0
    revised = projects.baseline('host', {'title': 'OzmaDelta implementation', 'nodes': nodes})
    first = changes.propose('operator', 'edit', 'sdk-project', base, 'Mark release milestone', revised)
    second = changes.propose(
        'luna',
        'clarify',
        'edit',
        first,
        'Clarify review title',
        {'title': 'Verify remote release milestone', 'desired': revised},
    )
    changes.review('reviewer', 'clarify', second, True)
    changes.review('reviewer', 'edit', changes.read('host', 'edit')['point'], True)
    view = projects.view('host', 'sdk-project')
    reviews = MetaChanges(ledger, 'rollups', authorize=allowed)
    projects.rollup('host', 'sdk-project', view['baseline'], reviews, 'delivery')
    return {'before': base, 'diff': changes.diff('host', 'edit'), **view}


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        report = run(Path(tmp))
        html = report.pop('gantt')
        if len(sys.argv) > 1:
            Path(sys.argv[1]).write_text(
                '<!doctype html><meta charset="utf-8"><title>OzmaDelta project</title>' + html
            )
        print(json.dumps(report, indent=2))
