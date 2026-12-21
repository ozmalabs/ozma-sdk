# SPDX-License-Identifier: MIT
"""Pack a contiguous prefix of immutable workflow events without losing replay."""

import json


def checkpoint(worker, *, limit=32):
    if type(limit) is not int or not 1 <= limit <= 48:
        raise ValueError('expected 1 to 48 events')
    journal = worker.journal
    leases = worker.leases
    lease = leases.acquire(worker.scope, worker.owner, worker.ttl_ns)
    try:
        revision, state = worker._load()
        start = state.get('packed', 0) + 1
        end = min(state['count'], start + limit - 1)
        if end < start:
            return start - 1
        key = leases._b64(journal.entries + 'pack/' + str(start))
        compare = [
            *journal._guard(lease),
            {'key': journal.key, 'target': 'MOD', 'mod_revision': str(revision)},
            {'key': key, 'target': 'VERSION', 'version': '0'},
        ]
        writes = []
        events = []
        for seq in range(start, end + 1):
            entry = leases._b64(journal.entries + str(seq))
            rows = leases._post('/v3/kv/range', {'key': entry}).get('kvs', [])
            if len(rows) != 1:
                raise ValueError('missing audit entry')
            events.append(json.loads(leases._unb64(rows[0]['value'])))
            compare.append({'key': entry, 'target': 'MOD', 'mod_revision': rows[0]['mod_revision']})
            writes.append({'request_delete_range': {'key': entry}})
        state['packed'] = end
        for dest, value in ((key, {'start': start, 'end': end, 'events': events}), (journal.key, state)):
            writes.append({'request_put': {'key': dest, 'value': leases._b64(journal._encode(value))}})
        result = leases._post('/v3/kv/txn', {'compare': compare, 'success': writes, 'failure': []})
        if result.get('succeeded') is not True:
            raise ValueError('checkpoint ownership or revision changed')
        return end
    finally:
        leases.release(lease)
