# SPDX-License-Identifier: MIT
"""Run a real Luna work order and independently observe publication of the checked-out commit."""

import subprocess
import sys
from pathlib import Path

from ozma_sdk.delta_governed import Governed
from ozma_sdk.delta_queue import WorkQueue
from ozma_sdk.delta_work import Work
from ozma_sdk.ozma_delta import Changes, Ledger


def command(*args):
    return subprocess.check_output(args, text=True, timeout=300).strip()


def run(root):
    root.mkdir(parents=True, exist_ok=False)
    commit = command('git', 'rev-parse', 'HEAD')
    if command('git', 'status', '--porcelain'):
        raise ValueError('clean checkout required')
    ledger = Ledger(root / 'ledger')
    trusted = set()
    changes = Changes(
        ledger,
        'sdk',
        authorize=lambda a, op, s, k: a in {'host', 'luna', 'publisher', 'observer'},
        admit=lambda *_: True,
    )
    changes.create('host', 'policy', 'policy', {'reviewers': ['observer'], 'quorum': 1})

    def create(key, kind, value):
        return changes.create('host', key, kind, value, policy='policy')

    create(
        'team',
        'team',
        {
            'version': 1,
            'members': {
                p: {'active': True, 'capabilities': [c]}
                for p, c in [('luna', 'inspect'), ('publisher', 'check'), ('observer', 'verify')]
            },
            'pools': {},
        },
    )
    projects = Governed(changes, 'team', verify=lambda p, a, e: (p['point'], a, e) in trusted)
    nodes = {}
    for name, who, cap, parents in [
        ('inspection', 'luna', 'inspect', []),
        ('publication', 'publisher', 'check', ['inspection']),
    ]:
        point = create(
            name + '-gate',
            'contract',
            {'checks': [{'field': name, 'op': 'eq', 'expected': commit}], 'proof': None},
        )
        create(
            name,
            'request',
            {'outcome': name + ' of ' + commit, 'contract': name + '-gate', 'contract_point': point},
        )
        nodes[name] = {'parents': parents, 'assignee': who, 'capability': cap, 'duration': 1}
    value = projects.baseline('host', {'title': 'SDK publication', 'nodes': nodes})
    base = create('release', 'project', value)
    work = Work(projects, WorkQueue(root / 'queue'))
    model = '9router/cx/gpt-6-luna'

    def inspect(*_):
        prompt = 'Read only. Run git rev-parse HEAD and git show HEAD:docs/ozmadelta-delivery-dag.md. Return the full commit hash and the title of node F. No other actions or agents.'
        return command(
            'omp',
            '--model',
            model,
            '--plan',
            model,
            '--slow',
            model,
            '--smol',
            model,
            '--no-title',
            '--no-prewalk',
            '--no-lsp',
            '--thinking',
            'medium',
            '-p',
            prompt,
        )

    def remote(*_):
        return command('git', 'ls-remote', 'origin', 'refs/heads/main').split()[0]

    for name, details in nodes.items():
        actor = details['assignee']
        attempt = work.enqueue(actor, 'release', base, name, base)
        work.run(actor, {'inspect': inspect, 'check': remote}, 360_000_000_000)
        output = work.queue.get(attempt)['result']
        if name == 'inspection':
            if (
                commit not in output
                or 'transfer' not in output.lower()
                or '| F Transfer |' not in command('git', 'show', commit + ':docs/ozmadelta-delivery-dag.md')
            ):
                raise ValueError('inspection failed')
        elif output != commit or remote() != commit:
            raise ValueError('publication not observed')
        evidence = ledger.append('host', 'observation', {name: commit, 'output': output}, parents=[attempt])
        trusted.add((value['pins'][name], attempt, evidence))
        print(
            name, commit, projects.satisfy('observer', 'release', base, name, attempt, evidence), flush=True
        )


if __name__ == '__main__':
    run(Path(sys.argv[1]))
