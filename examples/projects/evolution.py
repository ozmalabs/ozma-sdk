# SPDX-License-Identifier: MIT
"""Run from the SDK root. Each phase deliberately opens a new coordinator process."""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ozma_sdk.delta_agents import Agents, git
from ozma_sdk.ozma_delta import Changes, Governed, Ledger, Work, WorkQueue

TASKS = {
    'temporal': """Implement Timeline(changes,clock=time.time_ns). record(actor,key,status,*,valid_from,valid_until=None,reason,parents=()) -> ledger point, key an existing Changes resource, status established/unknown/contested/invalidated/expired/superseded/violated/waived. authorize 'determine' on key, 'reference' on parents. Use changes._transaction(), _get, _access, Ledger._insert and private SQL registration to avoid forged rows. as_of(actor,key,*,valid_at,known_at) returns latest applicable dict including point,status,recorded,reason or None, int nanoseconds, half-open valid interval, monotonically increasing recorded clock, scope isolation, historical access and expiry semantics. Test.""",
    'accounts': """Implement Accounts(path,limits) SQLite capacity and consumption accounts, limits dict resource->nonnegative int capacity. reserve(order,resource,units,start,end) idempotent exact replay, half-open integer time, reject overlapping excess atomically. settle(order,actual,rate) idempotent actual usage <= reserved, rate integer, report() returns JSON with planned and actual cost totals (planned reserved times rate, actual usage times rate), and per order. Validate inputs and persistence, concurrency tests. No external deps.""",
    'scenarios': """Implement fork(plan) detached validated delta_project plan, compare(plans,team,*,rates,budget) maps scenario names to delta_capacity.capacity output, merge(base,left,right) merges disjoint structural changes using delta_difference, reject conflicting edits including delete/update and combined invalid DAG, allow identical edits. Tests.""",
}


def main(root, phase):
    root.mkdir(parents=True, exist_ok=True)
    agents = Agents('.', root / 'agents')
    ledger = Ledger(root / 'ledger')
    changes = Changes(ledger, 'development', authorize=lambda *_: True, admit=lambda *_: True)
    trusted = set()
    projects = Governed(changes, 'team', verify=lambda p, a, e: (p['point'], a, e) in trusted)
    work = Work(projects, WorkQueue(root / 'queue'))
    if phase == 'start':
        base = git('.', 'rev-parse', 'HEAD')
        changes.create('host', 'rules', 'policy', {'reviewers': ['owner'], 'quorum': 1})

        def create(key, kind, value):
            return changes.create('host', key, kind, value, policy='rules')

        create('goal', 'objective', {'title': 'Adapt projects without losing history or duplicating work'})
        create(
            'team',
            'team',
            {
                'version': 1,
                'members': {
                    p: {'active': True, 'capabilities': ['implement', 'verify']} for p in [*TASKS, 'owner']
                },
                'pools': {},
            },
        )
        nodes = {}
        for name, task in TASKS.items():
            contract = create(
                name + '-gate',
                'contract',
                {'checks': [{'field': 'qualified', 'op': 'eq', 'expected': True}], 'proof': None},
            )
            create(name, 'request', {'outcome': task, 'contract': name + '-gate', 'contract_point': contract})
            nodes[name] = {'assignee': name, 'capability': 'implement', 'parents': [], 'duration': 2}
        baseline = create(
            'sdk', 'project', projects.baseline('host', {'title': 'Adaptive planning', 'nodes': nodes})
        )
        reference = ledger.append('git', 'base', base)
        for name in TASKS:
            attempt = work.enqueue(name, 'sdk', baseline, name, reference)

            def launch(point, pinned, artifact, name=name):
                prompt = (
                    f'Only create python/ozma_sdk/delta_{name}.py and conformance/suites/python/test_delta_{name}.py. No commits, no staging, no agents. Python 3.11 stdlib. Run PYTHONPATH=python python3 -m pytest -q conformance/suites/python/test_delta_{name}.py. Finish promptly. '
                    + pinned['value']['outcome']
                )
                return agents.launch(point, base, prompt)['identity']

            work.run(name, {'implement': launch}, 60000000000)
            (root / name).write_text(attempt)
        plan = changes.read('host', 'sdk')['value']
        plan['plan']['nodes']['accounts']['duration'] = 3
        proposal = changes.propose(
            'planner', 'extend', 'sdk', baseline, 'Allow an extra unit for accounting review', plan
        )
        changes.review('owner', 'extend', proposal, True)
        print('Revised active project', baseline, changes.read('owner', 'sdk')['point'])
    elif phase == 'collect':

        def collect(name):
            attempt = (root / name).read_text()
            job = agents.collect(attempt)
            print(
                name,
                job['tree'],
                job['receipt'],
                (agents.directory(attempt) / 'output').read_text()[-700:],
                flush=True,
            )

        with ThreadPoolExecutor(3) as pool:
            list(pool.map(collect, TASKS))
    elif phase == 'qualify':
        import hashlib
        import json
        import subprocess
        import time

        from ozma_sdk.delta_accounts import Accounts
        from ozma_sdk.delta_intent import corrective, link, replan
        from ozma_sdk.delta_temporal import Timeline

        old, new = changes.history('owner', 'sdk')[:2]
        revision = new['point']
        report = replan(projects, 'owner', 'sdk', old['point'], revision, running=list(TASKS))
        print('Replan', report)
        accounts = Accounts(root / 'usage.db', {'seconds': 1800})
        for name in report['continue_work']:
            if name in projects.view('owner', 'sdk')['results']:
                continue
            original = (root / name).read_text()
            job = agents.status(original)
            receipt = job['receipt']
            if (
                not receipt
                or receipt['exit']
                or receipt.get('provider_error')
                or receipt['head'] != job['spec']['base']
            ):
                raise ValueError('unverified worker')
            orders = [original]
            if name == 'temporal' and (root / 'correction').exists():
                orders.append((root / 'correction').read_text())
            for order in orders:
                times = agents.status(order)['receipt']
                accounts.reserve(order, 'seconds', 300, times['start'], times['end'])
                accounts.settle(order, (times['end'] - times['start'] + 999999999) // 1000000000, 1)
            paths = [
                Path('python/ozma_sdk/delta_' + name + '.py'),
                Path('conformance/suites/python/test_delta_' + name + '.py'),
            ]

            def digests(paths=paths):
                return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}

            snapshot = digests()
            source = {str(p): hashlib.sha256((Path(job['tree']) / p).read_bytes()).hexdigest() for p in paths}
            if any(line[3:] not in snapshot for line in receipt['changes'].splitlines()):
                raise ValueError('unexpected worker path')
            candidate = ledger.append(
                'development',
                'candidate',
                {'worker_files': source, 'integrated_files': snapshot, 'reviewer': 'host'},
                parents=orders,
            )
            attempt = projects.realize(name, 'sdk', revision, name, candidate)
            subprocess.run([sys.executable, '-m', 'pytest', '-q', str(paths[1])], check=True)
            if snapshot != digests():
                raise ValueError('candidate changed')
            evidence = ledger.append(
                'development', 'qualification', {'qualified': True, 'files': snapshot}, parents=[attempt]
            )
            trusted.add((new['value']['pins'][name], attempt, evidence))
            projects.satisfy('owner', 'sdk', revision, name, attempt, evidence)
        print('Costs', json.dumps(accounts.report()))
        print('Verified', projects.view('owner', 'sdk')['results'])

        def create(key, kind, value):
            if changes.history('host', key):
                saved = changes.read('host', key)
                if saved['kind'] != kind or saved['value'] != value:
                    raise ValueError('fixture changed')
                return saved['point']
            return changes.create('host', key, kind, value, policy='rules')

        if changes.history('host', 'recheck'):
            print('Already proposed', changes.read('host', 'recheck')['point'])
            return
        create('fixture', 'evidence', {'description': 'Synthetic calibration for impact exercise'})
        create('finding', 'decision', {'description': 'Fixture acceptance'})
        if not changes.history('host', 'supports'):
            link(changes, 'host', 'supports', 'supports', 'fixture', 'finding', 'rules')
        if not changes.history('host', 'verifies'):
            link(changes, 'host', 'verifies', 'verifies', 'finding', 'accounts', 'rules')
        create(
            'audit',
            'request',
            {
                'outcome': 'Recheck calibration',
                'contract': 'accounts-gate',
                'contract_point': changes.read('owner', 'accounts-gate')['point'],
            },
        )
        timeline = Timeline(changes)
        timeline.record('owner', 'fixture', 'invalidated', valid_from=0, reason='Simulated recall')
        print(
            'Impact exercise',
            corrective(
                projects,
                timeline,
                'scenarios',
                'sdk',
                'fixture',
                valid_at=0,
                known_at=time.time_ns(),
                proposal='recheck',
                review_node='audit',
            ),
        )
    else:
        raise ValueError('unknown phase')


if __name__ == '__main__':
    main(Path(sys.argv[1]), sys.argv[2])
