# SPDX-License-Identifier: MIT
"""An availability obligation and explicitly approved scale-up for one Deployment UID."""

import json

from .delta_operations import deployment_status


class ReplicaFloor:
    def __init__(self, operations, client, namespace, name, uid, minimum):
        if type(minimum) is not int or not 1 <= minimum <= 2147483647:
            raise ValueError('invalid replica floor')
        self.ops, self.client = operations, client
        self.namespace, self.name, self.uid, self.minimum = namespace, name, uid, minimum

    def _read(self):
        obj = self.client.read(self.namespace, self.name)
        facts = deployment_status(obj)
        if facts['uid'] != self.uid or obj['metadata'].get('deletionTimestamp'):
            raise ValueError('deployment replaced or terminating')
        facts['minimum'] = self.minimum
        facts['satisfied'] = (
            None if facts['available'] is None else min(facts['desired'], facts['available']) >= self.minimum
        )
        return facts

    def sample(self):
        from .infra_lock import scope_lock

        with scope_lock(self.ops.journal.path, self.ops.scope):
            return self._sample()

    def _sample(self):
        terminal = self.ops.project()
        parents = (terminal,) if terminal else ()
        try:
            facts = self._read()
        except Exception:
            self.ops._record({'uid': self.uid, 'minimum': self.minimum}, None, parents)
            raise
        return self.ops._record(facts, facts['satisfied'], parents)

    def _target(self, point):
        status = self.ops.status()
        if status['point'] != point or status['status'] != 'violated':
            raise ValueError('current violation required')
        facts = self._read()
        if facts != status['facts'] or facts['desired'] >= self.minimum or facts['satisfied'] is not False:
            raise ValueError('stale observation or capacity already requested')
        return facts

    def _artifact(self, facts):
        return json.dumps(
            {'operation': 'scale-up/1', 'scope': self.ops.scope, 'target': facts},
            sort_keys=True,
            separators=(',', ':'),
        ).encode()

    def _observe(self):
        facts = self._read()
        return {facts['address']: str(facts['desired'])}

    def propose(self, point):
        from .infra_lock import scope_lock

        with scope_lock(self.ops.journal.path, self.ops.scope):
            facts = self._target(point)
            events = self.ops.journal.history()['native']['events']
            if any(event.get('source') == 'incident:' + point for event in events):
                raise ValueError('already proposed; obtain a fresh observation')
            return self.ops.propose(
                point, self._artifact(facts), {facts['address']: str(self.minimum)}, self._observe
            )

    def apply(self, point, approval, *, actor, lease):
        facts = self._target(point)

        def guard():
            self.ops._incident(point)
            return self.ops.leases.check(lease)

        def execute(data, fence):
            if data != self._artifact(facts):
                raise ValueError('unexpected replica plan')
            self.client.scale(
                self.namespace,
                self.name,
                uid=self.uid,
                version=facts['version'],
                replicas=self.minimum,
                fence=fence,
                before_patch=guard,
            )
            return 0

        return self.ops.repair(
            point,
            approval,
            self._artifact(facts),
            lease=lease,
            actor=actor,
            execute=execute,
            observe=self._observe,
        )
