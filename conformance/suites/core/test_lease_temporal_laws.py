# SPDX-License-Identifier: MIT
"""Offline renewal time-boundary checks for the reference lease model.

These tests record observed reference-model comparisons. The normative prose
requires a fresh capacity observation and an active lease; it does not define
the equality behavior of ``validUntilMs``. Equality observations below are
therefore reported as model semantics, not additional normative requirements.
"""
import copy
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from resource_lease import Claim, HostLeaseAuthorityModel, LeaseError


DIMS = ('cpuMillis', 'memoryBytes', 'processCount', 'storageBytes')
GIB = 1 << 30


def authority():
    return HostLeaseAuthorityModel(
        'host-a', 4, 1,
        {'cpuMillis': 8000, 'memoryBytes': 20 * GIB, 'processCount': 100,
         'storageBytes': 10 * GIB},
        {'cpuMillis': 1000, 'memoryBytes': 2 * GIB, 'processCount': 5,
         'storageBytes': GIB},
        {dimension: 'hard' for dimension in DIMS},
        now_ms=1000, capacity_valid_until_ms=5000,
    )


def request(revision=1):
    return Claim('renewal-boundary', 4, revision, ('mesh-a', 'worker-a'),
                 ('coordinator', 'task-A', 7), 'a' * 64,
                 {'cpuMillis': 1000, 'memoryBytes': GIB, 'processCount': 1,
                  'storageBytes': 1024}, 0, 1000, 'hard')


def writer(lease, revision):
    return {
        'host_epoch': lease.host_epoch,
        'lease_epoch': lease.lease_epoch,
        'fencing_token': lease.fencing_token,
        'task_claim_epoch': lease.request.task_claim[2],
        'expected_revision': revision,
        'ttl_ms': 1000,
    }


def state(service):
    return copy.deepcopy({key: value for key, value in vars(service).items() if key != '_lock'})


class LeaseTemporalLaws(unittest.TestCase):
    def test_renewal_at_independent_lease_and_capacity_boundaries(self):
        # Observed model behavior: freshness is checked at renewal time, not
        # against the old lease's expiry or the newly requested expiry. At
        # now == valid_until, the reference code accepts the observation.
        for lease_age, capacity_age in product((-1, 0, 1), repeat=2):
            with self.subTest(ms_since_expiry=lease_age, ms_since_valid_until=capacity_age):
                service = authority()
                lease = service.admit(request())
                old_writer = writer(lease, service.revision)
                service.now_ms = lease.expires_at_ms + lease_age
                service.capacity_valid_until_ms = service.now_ms - capacity_age
                if lease_age >= 0 or capacity_age > 0:
                    before = state(service)
                    reason = 'stale or inactive' if lease_age >= 0 else 'capacity observation expired'
                    with self.assertRaisesRegex(LeaseError, reason):
                        service.renew(lease.lease_id, **old_writer)
                    self.assertEqual(state(service), before)
                    continue
                renewed = service.renew(lease.lease_id, **old_writer)
                self.assertEqual(service.revision, old_writer['expected_revision'] + 1)
                self.assertEqual(renewed.lease_epoch, 2)
                self.assertEqual(renewed.expires_at_ms, service.now_ms + old_writer['ttl_ms'])
                self.assertFalse(service.authorize(
                    lease.lease_id, host_epoch=old_writer['host_epoch'], lease_epoch=old_writer['lease_epoch'],
                    fencing_token=old_writer['fencing_token'], task_claim_epoch=old_writer['task_claim_epoch'],
                ), 'accepted renewal must invalidate the previous writer epoch')
                self.assertTrue(service.authorize(
                    lease.lease_id, host_epoch=lease.host_epoch, lease_epoch=renewed.lease_epoch,
                    fencing_token=renewed.fencing_token, task_claim_epoch=7,
                ))

    def test_stale_expected_revision_refuses_fresh_renewal_atomically(self):
        service = authority()
        lease = service.admit(request())
        args = writer(lease, service.revision)
        args['expected_revision'] -= 1
        self.assertLess(service.now_ms, service.capacity_valid_until_ms)
        self.assertLess(service.now_ms, lease.expires_at_ms)
        before = state(service)
        with self.assertRaisesRegex(LeaseError, 'stale or inactive'):
            service.renew(lease.lease_id, **args)
        self.assertEqual(state(service), before)

    def test_capacity_observation_expired_before_renewal_refuses_atomically(self):
        service = authority()
        lease = service.admit(request())
        args = writer(lease, service.revision)
        service.now_ms = 1500
        service.capacity_valid_until_ms = 1499
        self.assertLess(service.now_ms, lease.expires_at_ms)
        before = state(service)
        with self.assertRaisesRegex(LeaseError, 'capacity observation expired'):
            service.renew(lease.lease_id, **args)
        self.assertEqual(state(service), before)


if __name__ == '__main__':
    unittest.main()
