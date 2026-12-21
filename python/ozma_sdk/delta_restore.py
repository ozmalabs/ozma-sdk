# SPDX-License-Identifier: MIT
"""Operator-only restore to a fresh, isolated journal after retiring the source."""

from .delta_archive import load


def restore(worker, data, expected_digest):
    recipe, state = load(data, expected_digest)
    if len(state['audit']) > 48 * 99:
        raise ValueError('too many archive records for atomic restore')
    if recipe != worker.recipe or state['digest'] != worker.digest:
        raise ValueError('different workflow')
    journal = worker.journal
    leases = worker.leases
    lease = leases.acquire(worker.scope, worker.owner, worker.ttl_ns)
    try:
        compare = [*journal._guard(lease), {'key': journal.key, 'target': 'VERSION', 'version': '0'}]
        prefix = journal.entries
        compare.append(
            {
                'key': leases._b64(prefix),
                'range_end': leases._b64(prefix[:-1] + '0'),
                'target': 'VERSION',
                'version': '0',
            }
        )
        events = state['audit']
        state = {**state, 'packed': len(events), 'audit': []}
        writes = [{'request_put': {'key': journal.key, 'value': leases._b64(journal._encode(state))}}]
        for i in range(0, len(events), 48):
            batch = events[i : i + 48]
            pack = {'start': i + 1, 'end': i + len(batch), 'events': batch}
            writes.append(
                {
                    'request_put': {
                        'key': leases._b64(prefix + 'pack/' + str(i + 1)),
                        'value': leases._b64(journal._encode(pack)),
                    }
                }
            )
        result = leases._post('/v3/kv/txn', {'compare': compare, 'success': writes, 'failure': []})
        if result.get('succeeded') is not True:
            raise ValueError('destination occupied or ownership lost')
        return worker.status()
    finally:
        leases.release(lease)
