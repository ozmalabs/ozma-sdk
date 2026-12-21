# SPDX-License-Identifier: MIT
"""Configuration authority co-located with etcd leases; guarded compare-and-put."""

import hashlib
import json

from .delta_journal import EtcdJournal


class FencedConfig:
    def __init__(self, leases, scope):
        self.leases = leases
        self.scope = scope
        leases._key(scope)
        self.key = leases._b64('/ozma/config/' + hashlib.sha256(scope.encode()).hexdigest())

    def observe(self):
        rows = self.leases._post('/v3/kv/range', {'key': self.key}).get('kvs', [])
        if rows == []:
            return 0, None
        if type(rows) is not list or len(rows) != 1:
            raise ValueError('invalid configuration response')
        try:
            version = int(rows[0]['mod_revision'])
            value = json.loads(self.leases._unb64(rows[0]['value']))
            if version <= 0 or type(value) is not dict or rows[0]['key'] != self.key:
                raise ValueError
            EtcdJournal._encode(value)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError('invalid configuration response') from exc
        return version, value

    def apply(self, expected, config, lease):
        if lease.scope != self.scope or type(expected) is not int or expected < 0:
            raise ValueError('wrong scope or precondition')
        journal = EtcdJournal(self.leases, self.scope)
        value = journal._encode(config)
        result = self.leases._post(
            '/v3/kv/txn',
            {
                'compare': [
                    {'key': self.key, 'target': 'MOD', 'mod_revision': str(expected)},
                    *journal._guard(lease),
                ],
                'success': [{'request_put': {'key': self.key, 'value': self.leases._b64(value)}}],
                'failure': [],
            },
        )
        if result.get('succeeded') is not True:
            raise ValueError('stale target grant or configuration version')
        revision = int(result['header']['revision'])
        if self.observe() != (revision, json.loads(value)):
            raise RuntimeError('configuration changed before verification')
        return revision
