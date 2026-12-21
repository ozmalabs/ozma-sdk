# SPDX-License-Identifier: MIT
"""Linearizable etcd workflow state journal."""

import hashlib
import json

_MAX_STATE_BYTES = 512 * 1024  # allow for base64 and gateway response framing


class EtcdJournal:
    """Persist one bounded JSON state object for a workflow run."""

    def __init__(self, leases, run):
        if type(run) is not str or not run.strip():
            raise ValueError('expected nonempty run')
        self.leases = leases
        self.run = run
        digest = hashlib.sha256(run.encode('utf-8')).hexdigest()
        self.key = leases._b64('/ozma/workflows/' + digest)
        self.entries = '/ozma/workflow-events/' + digest + '/'
        self.lease_scope = 'workflow:' + run

    @staticmethod
    def _encode(state):
        if type(state) is not dict:
            raise ValueError('workflow state must be an object')
        try:
            encoded = json.dumps(state, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode(
                'utf-8'
            )
        except (TypeError, ValueError, UnicodeError) as exc:
            raise ValueError('workflow state must be valid JSON') from exc
        if len(encoded) > _MAX_STATE_BYTES:
            raise ValueError('workflow state exceeds size limit')
        return encoded.decode('utf-8')

    def read(self):
        result = self.leases._post('/v3/kv/range', {'key': self.key})
        kvs = result.get('kvs', [])
        if not kvs:
            return 0, None
        if len(kvs) != 1:
            raise ValueError('invalid workflow journal range response')
        try:
            revision = int(kvs[0]['mod_revision'])
            raw = self.leases._unb64(kvs[0]['value'])
            if len(raw.encode('utf-8')) > _MAX_STATE_BYTES:
                raise ValueError
            state = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        except (KeyError, TypeError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError('invalid workflow journal entry') from exc
        if revision <= 0 or type(state) is not dict:
            raise ValueError('invalid workflow journal entry')
        return revision, state

    def _guard(self, lease):
        lease_key = self.leases._key(lease.scope)
        lease_value = self.leases._b64(
            json.dumps({'owner': lease.owner, 'token': lease.token}, separators=(',', ':'))
        )
        lease_id = lease.token.partition(':')[0]
        try:
            if not lease_id.isdecimal() or int(lease_id) <= 0:
                raise ValueError
        except (AttributeError, ValueError) as exc:
            raise ValueError('invalid lease token') from exc
        return [
            {'key': lease_key, 'target': 'CREATE', 'create_revision': str(lease.fence)},
            {'key': lease_key, 'target': 'MOD', 'mod_revision': str(lease.fence)},
            {'key': lease_key, 'target': 'VALUE', 'value': lease_value},
            {'key': lease_key, 'target': 'LEASE', 'lease': lease_id},
        ]

    def history(self, count, *, after=0):
        if type(count) is not int or type(after) is not int or not 0 <= after <= count:
            raise ValueError('invalid audit interval')
        if after == count:
            return
        snapshot = self.leases._post('/v3/kv/range', {'key': self.key})
        revision = snapshot['header']['revision']
        rows = snapshot.get('kvs', [])
        if len(rows) != 1:
            raise ValueError('missing journal')
        state = json.loads(self.leases._unb64(rows[0]['value']))
        packed = state.get('packed', 0)
        if type(packed) is not int or not 0 <= packed <= state['count'] or count > state['count']:
            raise ValueError('invalid audit checkpoint')
        seq = 1 if after < packed else after + 1
        while seq <= count:
            key = self.leases._b64(self.entries + ('pack/' if seq <= packed else '') + str(seq))
            rows = self.leases._post('/v3/kv/range', {'key': key, 'revision': revision}).get('kvs', [])
            if len(rows) != 1:
                raise ValueError('missing audit record')
            value = json.loads(self.leases._unb64(rows[0]['value']))
            if seq > packed:
                yield value
                seq += 1
                continue
            events = value.get('events') if isinstance(value, dict) else None
            if (
                not isinstance(events, list)
                or not 1 <= len(events) <= 48
                or value.get('start') != seq
                or value.get('end') != seq + len(events) - 1
                or value['end'] > packed
                or any(type(e) is not dict for e in events)
            ):
                raise ValueError('invalid checkpoint')
            for event in events:
                if after < seq <= count:
                    yield event
                seq += 1

    def commit(self, expected, state, lease, *, target=None, event=None):
        if type(expected) is not int or expected < 0:
            raise ValueError('expected revision must be a nonnegative integer')
        if lease.scope != self.lease_scope:
            raise ValueError('lease scope does not match workflow')
        value = self._encode(state)
        compare = [
            {'key': self.key, 'target': 'VERSION', 'version': '0'}
            if expected == 0
            else {'key': self.key, 'target': 'MOD', 'mod_revision': str(expected)},
            *self._guard(lease),
        ]
        if target is not None:
            compare.extend(self._guard(target))
        writes = [{'request_put': {'key': self.key, 'value': self.leases._b64(value)}}]
        if event is not None:
            key = self.leases._b64(self.entries + str(state['count']))
            compare.append({'key': key, 'target': 'VERSION', 'version': '0'})
            writes.append({'request_put': {'key': key, 'value': self.leases._b64(self._encode(event))}})
        result = self.leases._post(
            '/v3/kv/txn',
            {
                'compare': compare,
                # Only the lock expires. The journal must outlive its writer.
                'success': writes,
                'failure': [],
            },
        )
        if result.get('succeeded') is not True:
            raise ValueError('workflow revision or lease is stale')
        revision = int(result.get('header', {}).get('revision', 0))
        if revision <= 0:
            raise RuntimeError('etcd txn response missing revision')
        return revision
