# SPDX-License-Identifier: MIT
"""Etcd-coordinated operation DAG with explicit recovery of ambiguous effects."""

from copy import deepcopy
from graphlib import TopologicalSorter

from .delta_journal import EtcdJournal
from .delta_recipe import dependencies, validate


class Takeover:
    def __init__(self, recipe, leases, *, owner, ttl_ns):
        self.recipe = deepcopy(recipe)
        self.digest = validate(self.recipe)
        self.deps = dependencies(self.recipe)
        self.order = tuple(TopologicalSorter(self.deps).static_order())
        self.leases, self.owner, self.ttl_ns = leases, owner, ttl_ns
        self.scope = 'workflow:' + self.recipe['run']
        if any(n['scope'].startswith('workflow:') for n in self.recipe['nodes'].values()):
            raise ValueError('reserved workflow lease namespace')
        self.journal = EtcdJournal(leases, self.recipe['run'])

    def _load(self):
        revision, state = self.journal.read()
        if state is None:
            state = {
                'digest': self.digest,
                'undo': False,
                'nodes': {n: 'pending' for n in self.order},
                'audit': [],
            }
        if state.get('digest') != self.digest or validate(self.recipe) != self.digest:
            raise ValueError('workflow binding changed')
        allowed = (
            'pending',
            'running',
            'succeeded',
            'failed',
            'compensating',
            'compensated',
            'compensation_failed',
        )
        if (
            type(state.get('nodes')) is not dict
            or state['nodes'].keys() != self.deps.keys()
            or any(s not in allowed for s in state['nodes'].values())
            or type(state.get('undo')) is not bool
            or type(state.get('audit')) is not list
            or any(type(e) is not dict or e.get('status') not in allowed for e in state['audit'])
        ):
            raise ValueError('invalid workflow journal')
        return revision, state

    def status(self):
        return self._load()[1]

    def reconcile(self, name, success, *, evidence):
        """Operator only, after stopping the old worker and observing the external target."""
        if type(success) is not bool or type(evidence) is not str or not evidence.strip():
            raise ValueError('explicit observation required')
        leader = self.leases.acquire(self.scope, self.owner, self.ttl_ns)
        try:
            rev, state = self._load()
            prior = state['nodes'].get(name)
            if prior not in ('running', 'compensating'):
                raise ValueError('expected interrupted node')
            target = self.recipe['nodes'][name]['scope']
            lease = self.leases.acquire(target, self.owner, self.ttl_ns)
            try:
                outcomes = (
                    ('succeeded', 'failed') if prior == 'running' else ('compensated', 'compensation_failed')
                )
                state['nodes'][name] = outcomes[0 if success else 1]
                state['audit'].append(
                    {
                        'node': name,
                        'owner': self.owner,
                        'evidence': evidence,
                        'status': state['nodes'][name],
                        'fence': lease.fence,
                    }
                )
                self.journal.commit(rev, state, leader, target=lease)
            finally:
                self.leases.release(lease)
            return state
        finally:
            self.leases.release(leader)

    def run(self, handlers, *, compensate=False):
        if type(compensate) is not bool:
            raise ValueError('expected boolean compensation flag')
        nodes = deepcopy(self.recipe['nodes'])
        handlers = dict(handlers)
        key = 'compensate' if compensate else 'forward'
        if set(handlers) != {n[key] for n in nodes.values()} or not all(
            callable(h) for h in handlers.values()
        ):
            raise ValueError('expected exact approved operation bindings')
        leader = self.leases.acquire(self.scope, self.owner, self.ttl_ns)
        try:
            rev, state = self._load()
            statuses = state['nodes']
            if {'running', 'compensating'}.intersection(statuses.values()):
                raise ValueError('operator reconciliation required')
            if state['undo'] and not compensate:
                raise ValueError('forward execution closed')
            if not rev:
                rev = self.journal.commit(rev, state, leader)
            for name in reversed(self.order) if compensate else self.order:
                if compensate:
                    if statuses[name] not in ('succeeded', 'compensation_failed') or any(
                        statuses[child] not in ('compensated', 'failed', 'pending')
                        for child, parents in self.deps.items()
                        if name in parents
                    ):
                        continue
                    state['undo'] = True
                    start, done, failed = 'compensating', 'compensated', 'compensation_failed'
                else:
                    if statuses[name] != 'pending' or any(
                        statuses[p] != 'succeeded' for p in self.deps[name]
                    ):
                        continue
                    start, done, failed = 'running', 'succeeded', 'failed'
                node = nodes[name]
                lease = self.leases.acquire(node['scope'], self.owner, self.ttl_ns)
                try:
                    statuses[name] = start
                    audit = {'node': name, 'owner': self.owner, 'fence': lease.fence, 'leader': leader.fence}
                    state['audit'].append({**audit, 'status': start})
                    rev = self.journal.commit(rev, state, leader, target=lease)
                    self.leases.check(leader)
                    self.leases.check(lease)
                    result = handlers[node[key]](node['scope'], lease)
                    if type(result) is not bool:
                        raise ValueError('ambiguous result')
                    self.leases.check(lease)
                    statuses[name] = done if result else failed
                    state['audit'].append({**audit, 'status': statuses[name]})
                    rev = self.journal.commit(rev, state, leader, target=lease)
                finally:
                    self.leases.release(lease)
            return state
        finally:
            self.leases.release(leader)
