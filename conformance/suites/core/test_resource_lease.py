# SPDX-License-Identifier: MIT
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from resource_lease import Claim, HostLeaseAuthorityModel, LeaseError

SCHEMA = json.loads((ROOT / "spec/schemas/core/resource-lease-v1.schema.json").read_text())
VECTOR = json.loads((ROOT / "conformance/golden/resource-lease-v1.json").read_text())
GIB = 1 << 30
DIMS = ("cpuMillis", "memoryBytes", "processCount", "storageBytes")


def claim(request_id, *, memory, retained=0, epoch=4, revision=1, task_epoch=7):
    return Claim(request_id, epoch, revision, ("mesh-a", "worker-a"),
                 ("ozagia-bootstrap", f"task-{request_id}", task_epoch), "a" * 64,
                 {"cpuMillis": 1000, "memoryBytes": memory, "processCount": 1,
                  "storageBytes": 1024}, retained, 1000, "hard")


def authority(*, memory=20 * GIB, reserve=2 * GIB):
    return HostLeaseAuthorityModel(
        "ozmaos-node-a", 4, 1,
        {"cpuMillis": 8000, "memoryBytes": memory, "processCount": 100,
         "storageBytes": 100 * GIB},
        {"cpuMillis": 1000, "memoryBytes": reserve, "processCount": 5,
         "storageBytes": GIB},
        {dimension: "hard" for dimension in DIMS}, now_ms=1000,
        capacity_valid_until_ms=2000)


class ResourceLease(unittest.TestCase):
    def test_schema_and_oom_vector(self):
        Draft202012Validator.check_schema(SCHEMA)
        Draft202012Validator(SCHEMA).validate(VECTOR["contract"])
        request = {"request": VECTOR["scenario"]["requestTemplate"], "expectedRevision": 1}
        self.assertEqual(request["request"]["expectedHostEpoch"], VECTOR["contract"]["hostEpoch"])
        service = authority()
        Draft202012Validator(SCHEMA).validate({**VECTOR["contract"], "requests": [request]})
        Draft202012Validator(SCHEMA).validate({**VECTOR["contract"],
                                              "events": VECTOR["lifecycle"]["events"]})
        granted = []
        for index in range(1, 6):
            try:
                granted.append(service.admit(claim(f"client-{index}", memory=6 * GIB,
                                                   revision=service.revision)))
            except LeaseError as error:
                self.assertIn("capacity exceeded: memoryBytes", str(error))
        self.assertEqual(len(granted), VECTOR["scenario"]["expectedGranted"])
        self.assertEqual(5 - len(granted), VECTOR["scenario"]["expectedDenied"])
        self.assertLessEqual(sum(x.request.resources["memoryBytes"] for x in granted), 18 * GIB)

    def test_equal_burst_with_and_without_reserve_and_displaced_work(self):
        results = {}
        for label, reserve in (("with", 2 * GIB), ("without", 0)):
            service = authority(memory=20 * GIB, reserve=reserve)
            granted = 0
            denied_work = []
            for index in range(1, 6):
                try:
                    service.admit(claim(f"{label}-client-{index}", memory=6 * GIB,
                                        revision=service.revision))
                    granted += 1
                except LeaseError as error:
                    self.assertIn("capacity exceeded: memoryBytes", str(error))
                    denied_work.append((f"burst-{index}", 6 * GIB))
            results[label] = (granted, len(denied_work), sum(item[1] for item in denied_work))
        self.assertEqual(results["with"], (3, 2, 12 * GIB))
        self.assertEqual(results["without"], results["with"])
        self.assertEqual(VECTOR["scenario"]["comparison"]["displacedWorkItemsBothPolicies"], 2)
        self.assertEqual(VECTOR["scenario"]["comparison"]["displacedDemandBytesBothPolicies"], 12 * GIB)
        comparison = VECTOR["scenario"]["comparison"]
        self.assertEqual(comparison["sameBurstClientCount"] * comparison["sameBurstClaimBytesPerClient"], 30 * GIB)
        self.assertEqual(comparison["withReserveBytes"] - comparison["withoutReserveBytes"], 2 * GIB)
        self.assertEqual(comparison["remainingBudgetAfterThreeGrantsWithReserve"], 0)
        self.assertEqual(comparison["remainingBudgetAfterThreeGrantsWithoutReserve"], 2 * GIB)
        self.assertEqual(comparison["withReserveGranted"], comparison["withoutReserveGranted"])
        self.assertEqual(comparison["displacedWorkItemsBothPolicies"], 5 - comparison["withReserveGranted"])
        self.assertEqual(VECTOR["lifecycle"]["recovery"]["retainedSharedMemoryBytesAfterRelease"], 2 * GIB)
        self.assertEqual(VECTOR["lifecycle"]["recovery"]["recoveryBytesObserved"], GIB)

    def test_concurrent_clients_serialize_and_never_overbook(self):
        service = authority(memory=38 * GIB, reserve=2 * GIB)
        def request(index):
            for _ in range(10):
                try:
                    expected = service.revision
                    return service.admit(claim(f"parallel-{index}", memory=6 * GIB,
                                               revision=expected)).lease_id
                except LeaseError as error:
                    if "revision conflict" not in str(error):
                        return None
            return None
        with ThreadPoolExecutor(max_workers=5) as pool:
            first = list(pool.map(request, range(5)))
        self.assertEqual(sum(value is not None for value in first), 5)
        with ThreadPoolExecutor(max_workers=5) as pool:
            second = list(pool.map(request, range(5, 10)))
        self.assertEqual(sum(value is not None for value in second), 1)
        self.assertEqual(service._held("memoryBytes"), 36 * GIB)

    def test_full_vector_failure_is_atomic_and_retry_is_bound(self):
        service = authority()
        bad = claim("partial", memory=19 * GIB)
        with self.assertRaisesRegex(LeaseError, "memoryBytes"):
            service.admit(bad)
        self.assertEqual(service.leases, {})
        self.assertEqual(service.revision, 1)
        original = claim("same", memory=GIB)
        self.assertEqual(service.admit(original), service.admit(original))
        with self.assertRaisesRegex(LeaseError, "idempotency conflict"):
            service.admit(claim("same", memory=2 * GIB))

    def test_admit_exact_integer_identity_fields_before_idempotent_replay(self):
        service = authority()
        original = claim("exact-fields", memory=GIB)
        lease = service.admit(original)
        before = (dict(service.leases), dict(service.receipts), service.revision,
                  service._next_lease, service._next_fence)
        for field, invalid in (
            ("expected_host_epoch", True), ("expected_host_epoch", 4.0),
            ("expected_revision", True), ("expected_revision", 1.0),
            ("ttl_ms", True), ("ttl_ms", 1000.0),
        ):
            with self.subTest(field=field, invalid=invalid):
                with self.assertRaisesRegex(LeaseError, "invalid bounded"):
                    service.admit(replace(original, **{field: invalid}))
                self.assertEqual((service.leases, service.receipts, service.revision,
                                  service._next_lease, service._next_fence), before)
        self.assertIs(service.admit(original), lease)

    def test_authorize_and_renew_reject_integer_aliases_without_mutation(self):
        service = authority()
        lease = service.admit(claim("exact-authorize-renew", memory=GIB))
        valid = dict(host_epoch=4, lease_epoch=1, fencing_token=lease.fencing_token,
                     task_claim_epoch=7)
        before = (lease.lease_epoch, lease.expires_at_ms, service.revision)
        for field, invalid in (("host_epoch", True), ("lease_epoch", 1.0),
                               ("fencing_token", float(lease.fencing_token)),
                               ("task_claim_epoch", 7.0)):
            with self.subTest(authorize_field=field):
                self.assertFalse(service.authorize(lease.lease_id, **(valid | {field: invalid})))
                self.assertEqual((lease.lease_epoch, lease.expires_at_ms, service.revision), before)

        renewal = valid | {"expected_revision": service.revision, "ttl_ms": 1500}
        for field, invalid in (
            ("host_epoch", 4.0), ("lease_epoch", True),
            ("fencing_token", float(lease.fencing_token)),
            ("task_claim_epoch", True), ("expected_revision", float(service.revision)),
            ("ttl_ms", 1500.0),
        ):
            with self.subTest(renew_field=field):
                with self.assertRaisesRegex(LeaseError, "stale or inactive"):
                    service.renew(lease.lease_id, **(renewal | {field: invalid}))
                self.assertEqual((lease.lease_epoch, lease.expires_at_ms, service.revision), before)

    def test_system_reserve_and_stale_capacity(self):
        service = authority(memory=8 * GIB, reserve=2 * GIB)
        service.admit(claim("fit", memory=6 * GIB))
        with self.assertRaisesRegex(LeaseError, "memoryBytes"):
            service.admit(claim("reserve", memory=1, revision=service.revision))
        service = authority()
        service.now_ms = 2001
        with self.assertRaisesRegex(LeaseError, "observation expired"):
            service.admit(claim("stale", memory=1))

    def test_refresh_capacity_rejects_noninteger_and_out_of_range_time_without_mutation(self):
        service = authority()
        before = (service.host_epoch, service.observed.copy(), service.now_ms,
                  service.capacity_valid_until_ms, service.revision)
        available = service.observed.copy()
        invalid_cases = (
            {"host_epoch": True}, {"host_epoch": 4.0}, {"host_epoch": float("nan")},
            {"observed_at_ms": True}, {"observed_at_ms": 1000.0},
            {"observed_at_ms": float("nan")}, {"observed_at_ms": -1},
            {"observed_at_ms": 9007199254740992},
            {"valid_until_ms": True}, {"valid_until_ms": 2000.0},
            {"valid_until_ms": float("nan")}, {"valid_until_ms": -1},
            {"valid_until_ms": 9007199254740992},
        )
        for changes in invalid_cases:
            arguments = {"host_epoch": 4, "observed_at_ms": 1000,
                         "valid_until_ms": 3000, "available": available}
            arguments.update(changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(LeaseError, "invalid or stale"):
                service.refresh_capacity(**arguments)
            self.assertEqual((service.host_epoch, service.observed, service.now_ms,
                              service.capacity_valid_until_ms, service.revision), before)

    def test_refresh_capacity_accepts_valid_bounded_integer_update(self):
        service = authority()
        available = service.observed | {"memoryBytes": 21 * GIB}
        service.refresh_capacity(host_epoch=4, observed_at_ms=1000,
                                 valid_until_ms=3000, available=available)
        self.assertEqual(service.observed, available)
        self.assertEqual((service.now_ms, service.capacity_valid_until_ms, service.revision),
                         (1000, 3000, 2))

    def test_stale_epochs_and_task_claim_cannot_renew(self):
        service = authority()
        lease = service.admit(claim("renew", memory=GIB))
        updated = service.renew(lease.lease_id, host_epoch=4, lease_epoch=1,
                                fencing_token=lease.fencing_token, task_claim_epoch=7,
                                expected_revision=service.revision, ttl_ms=1500)
        self.assertEqual(updated.lease_epoch, 2)
        for values in (
            dict(host_epoch=4, lease_epoch=1, task_claim_epoch=7),
            dict(host_epoch=4, lease_epoch=2, task_claim_epoch=8),
            dict(host_epoch=3, lease_epoch=2, task_claim_epoch=7),
        ):
            with self.assertRaisesRegex(LeaseError, "stale or inactive"):
                service.renew(lease.lease_id, fencing_token=lease.fencing_token,
                              expected_revision=service.revision, ttl_ms=1000, **values)
        service.advance_epoch()
        with self.assertRaisesRegex(LeaseError, "stale or inactive"):
            service.renew(lease.lease_id, host_epoch=4, lease_epoch=2,
                          fencing_token=lease.fencing_token, task_claim_epoch=7,
                          expected_revision=service.revision, ttl_ms=1000)
        self.assertEqual(lease.phase, "recovery_hold")

    def test_expiry_fence_and_release_require_drain_ack(self):
        service = authority(memory=8 * GIB, reserve=2 * GIB)
        lease = service.admit(claim("expire", memory=6 * GIB))
        service.now_ms = lease.expires_at_ms
        self.assertFalse(service.authorize(lease.lease_id, host_epoch=4, lease_epoch=1,
                                           fencing_token=lease.fencing_token, task_claim_epoch=7))
        token = service.expire_and_fence(lease.lease_id)
        with self.assertRaisesRegex(LeaseError, "mismatch or undrained"):
            service.confirm_release(lease.lease_id, host_epoch=4,
                                    fencing_token=token, effects_drained=False)
        with self.assertRaisesRegex(LeaseError, "capacity exceeded"):
            service.admit(claim("still-held", memory=1, revision=service.revision))
        before_release = (lease.phase, lease.accepted_fencing_token, service.revision)
        for kwargs in (
            {"host_epoch": True}, {"host_epoch": 4.0},
            {"fencing_token": True}, {"fencing_token": float(token)},
            {"effects_drained": 1}, {"effects_drained": "true"},
            {"effects_drained": None},
        ):
            arguments = {"host_epoch": 4, "fencing_token": token, "effects_drained": True}
            arguments.update(kwargs)
            with self.subTest(release=kwargs), self.assertRaisesRegex(LeaseError, "mismatch or undrained"):
                service.confirm_release(lease.lease_id, **arguments)
            self.assertEqual((lease.phase, lease.accepted_fencing_token, service.revision), before_release)
        service.confirm_release(lease.lease_id, host_epoch=4,
                                fencing_token=token, effects_drained=True)
        service.admit(claim("after-drain", memory=6 * GIB, revision=service.revision))

    def test_process_death_does_not_reclaim_shared_memory(self):
        service = authority(memory=10 * GIB, reserve=2 * GIB)
        lease = service.admit(claim("shared", memory=2 * GIB, retained=2 * GIB))
        service.now_ms = lease.expires_at_ms
        self.assertFalse(service.authorize(lease.lease_id, host_epoch=4, lease_epoch=1,
                                           fencing_token=lease.fencing_token, task_claim_epoch=7))
        token = service.expire_and_fence(lease.lease_id)
        service.confirm_release(lease.lease_id, host_epoch=4, fencing_token=token,
                                effects_drained=True)
        # Process exit and host release do not release the separately retained
        # segment. No recovery observation has yet been made.
        with self.assertRaisesRegex(LeaseError, "memoryBytes"):
            service.admit(claim("after-death", memory=7 * GIB, revision=service.revision))
        service.record_retained_allocation("shm-1", lease.lease_id, token, 2 * GIB)
        before_replay = (dict(service.retained), service.revision)
        for invalid_fence in (True, float(token)):
            with self.subTest(retained_replay_fence=invalid_fence):
                with self.assertRaisesRegex(LeaseError, "retained memory"):
                    service.record_retained_allocation("shm-1", lease.lease_id,
                                                       invalid_fence, 2 * GIB)
                self.assertEqual((service.retained, service.revision), before_replay)
        service.record_retained_allocation("shm-1", lease.lease_id, token, 2 * GIB)
        self.assertEqual((service.retained, service.revision), before_replay)
        with self.assertRaisesRegex(LeaseError, "memoryBytes"):
            service.admit(claim("before-recovery", memory=7 * GIB, revision=service.revision))
        service.confirm_reclamation("shm-1", host_epoch=4, lease_id=lease.lease_id,
                                    fencing_token=token, bytes_reclaimed=GIB,
                                    report_id="reclaim-one")
        service.confirm_reclamation("shm-1", host_epoch=4, lease_id=lease.lease_id,
                                    fencing_token=token, bytes_reclaimed=GIB,
                                    report_id="reclaim-one")
        self.assertEqual(service._held("memoryBytes"), GIB)
        with self.assertRaisesRegex(LeaseError, "memoryBytes"):
            service.admit(claim("reclamation-is-not-capacity", memory=8 * GIB,
                                revision=service.revision))
        service.refresh_capacity(host_epoch=4, observed_at_ms=service.now_ms,
                                 valid_until_ms=service.now_ms + 1000,
                                 available=service.observed | {"memoryBytes": 10 * GIB + GIB})
        service.admit(claim("after-observed-recovery", memory=7 * GIB,
                            revision=service.revision))
        with self.assertRaisesRegex(LeaseError, "reclamation report ID conflict"):
            service.confirm_reclamation("shm-1", host_epoch=4, lease_id=lease.lease_id,
                                        fencing_token=token, bytes_reclaimed=GIB // 4,
                                        report_id="reclaim-one")

    def test_partial_allocation_reports_preserve_unreported_hold_and_original_bound(self):
        service = authority(memory=12 * GIB, reserve=2 * GIB)
        lease = service.admit(claim("partial-report", memory=GIB, retained=4 * GIB))
        service.now_ms = lease.expires_at_ms
        token = service.expire_and_fence(lease.lease_id)
        service.confirm_release(lease.lease_id, host_epoch=4, fencing_token=token,
                                effects_drained=True)

        service.record_retained_allocation("shm-a", lease.lease_id, token, 2 * GIB)
        before_conflict = (dict(service.retained), service.revision)
        with self.assertRaisesRegex(LeaseError, "allocation receipt conflict"):
            service.record_retained_allocation("shm-a", lease.lease_id, token, GIB)
        self.assertEqual((service.retained, service.revision), before_conflict)
        service.confirm_reclamation("shm-a", host_epoch=4, lease_id=lease.lease_id,
                                    fencing_token=token, bytes_reclaimed=GIB,
                                    report_id="partial-a")
        self.assertEqual(service._held("memoryBytes"), 3 * GIB)
        # An implicit report consumes the remaining allocation. Its retry
        # must use the original receipt amount after the row reaches zero.
        service.confirm_reclamation("shm-a", host_epoch=4, lease_id=lease.lease_id,
                                    fencing_token=token)
        self.assertEqual(service._held("memoryBytes"), 2 * GIB)
        before_replay = (dict(service.retained), dict(service.reclamation_receipts), service.revision)
        service.confirm_reclamation("shm-a", host_epoch=4, lease_id=lease.lease_id,
                                    fencing_token=token)
        self.assertEqual((service.retained, service.reclamation_receipts, service.revision), before_replay)
        for kwargs, message in (
            ({"host_epoch": 3}, "stale or mismatched"),
            ({"host_epoch": 4.0}, "stale or mismatched"),
            ({"fencing_token": float(token)}, "stale or mismatched"),
            ({"report_id": "partial-a"}, "report ID conflict"),
            ({"bytes_reclaimed": GIB}, "report ID conflict"),
            ({"bytes_reclaimed": GIB // 2}, "report ID conflict"),
            ({"bytes_reclaimed": True}, "stale or mismatched"),
        ):
            arguments = {"host_epoch": 4, "lease_id": lease.lease_id, "fencing_token": token}
            arguments.update(kwargs)
            with self.subTest(retry=kwargs), self.assertRaisesRegex(LeaseError, message):
                service.confirm_reclamation("shm-a", **arguments)
            self.assertEqual((service.retained, service.reclamation_receipts, service.revision), before_replay)
        # The original two-GiB allocation remains the same idempotent receipt
        # after its remaining bytes have been partially reclaimed.
        revision = service.revision
        service.record_retained_allocation("shm-a", lease.lease_id, token, 2 * GIB)
        self.assertEqual(service.revision, revision)

        # Original allocations, not only their unreclaimed remainder, consume
        # the declared per-lease allowance.
        service.record_retained_allocation("shm-b", lease.lease_id, token, 2 * GIB)
        before = (dict(service.retained), service.revision)
        with self.assertRaisesRegex(LeaseError, "allocation total exceeds"):
            service.record_retained_allocation("shm-c", lease.lease_id, token, 1)
        self.assertEqual((service.retained, service.revision), before)

    def test_minimum_enforcement_refuses_weaker_backend(self):
        service = authority()
        service.enforcement["memoryBytes"] = "best_effort"
        with self.assertRaisesRegex(LeaseError, "enforcement below requested minimum"):
            service.admit(claim("requires-hard-memory", memory=GIB))
        best_effort = Claim(**(claim("accept-best-effort", memory=GIB).__dict__ |
                               {"minimum_enforcement": "best_effort"}))
        self.assertEqual(service.admit(best_effort).phase, "active")

    def test_task_claim_is_not_a_host_lease(self):
        task_claim = VECTOR["scenario"]["requests"][0]
        self.assertNotIn("hostEpoch", task_claim)
        self.assertNotIn("leaseEpoch", task_claim)
        self.assertNotIn("fencingToken", task_claim)


if __name__ == "__main__":
    unittest.main()
