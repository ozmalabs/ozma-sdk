# SPDX-License-Identifier: MIT
"""Offline semantics for the draft host resource-lease vectors.

This reference is not a host authority, persistence layer or enforcement
backend. Production callers must delegate mutations to their host coordinator.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from threading import RLock
from typing import Mapping

DIMENSIONS = ("cpuMillis", "memoryBytes", "processCount", "storageBytes")
MAX_AMOUNT = 1 << 50
MAX_TTL_MS = 300_000
MAX_LEASES = 4096
ENFORCEMENT_RANK = {"unsupported": 0, "observe_only": 1, "best_effort": 2, "hard": 3}
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/_-]{0,127}$")


class LeaseError(ValueError):
    pass


@dataclass(frozen=True)
class Claim:
    request_id: str
    expected_host_epoch: int
    expected_revision: int
    owner: tuple[str, str]
    task_claim: tuple[str, str, int]
    workload_digest: str
    resources: Mapping[str, int]
    retained_shared_memory_bytes: int
    ttl_ms: int
    minimum_enforcement: str = "hard"


@dataclass
class Lease:
    lease_id: str
    request: Claim
    host_epoch: int
    lease_epoch: int
    fencing_token: int
    expires_at_ms: int
    phase: str = "active"
    required_fencing_token: int | None = None
    accepted_fencing_token: int | None = None
    effects_drained: bool = False


@dataclass
class HostLeaseAuthorityModel:
    """Single-host, serialized reference transition model."""

    host_id: str
    host_epoch: int
    revision: int
    observed: dict[str, int]
    system_reserve: dict[str, int]
    enforcement: dict[str, str]
    now_ms: int = 0
    leases: dict[str, Lease] = field(default_factory=dict)
    # Remaining bytes, lease ID, fence, phase, original allocation bytes.
    retained: dict[str, tuple[int, str, int, str, int]] = field(default_factory=dict)
    # Preserve whether the caller requested all remaining bytes or an explicit amount.
    reclamation_receipts: dict[str, tuple[str, int, int, str, bool]] = field(default_factory=dict)
    receipts: dict[str, tuple[Claim, str]] = field(default_factory=dict)
    _next_lease: int = 1
    _next_fence: int = 1
    capacity_valid_until_ms: int = 9007199254740991
    _lock: RLock = field(default_factory=RLock, repr=False)

    def _validate_claim(self, claim: Claim) -> None:
        if (not ID_PATTERN.fullmatch(claim.request_id)
                or type(claim.expected_host_epoch) is not int
                or type(claim.expected_revision) is not int
                or type(claim.ttl_ms) is not int
                or claim.expected_host_epoch < 1 or claim.expected_revision < 1
                or any(not isinstance(x, str) or not ID_PATTERN.fullmatch(x)
                       for x in (*claim.owner, *claim.task_claim[:2]))
                or type(claim.task_claim[2]) is not int or claim.task_claim[2] < 1
                or len(claim.resources) != len(DIMENSIONS)
                or set(claim.resources) != set(DIMENSIONS)
                or any(type(v) is not int or not 0 <= v <= MAX_AMOUNT for v in claim.resources.values())
                or not any(claim.resources.values())
                or type(claim.retained_shared_memory_bytes) is not int
                or not 0 <= claim.retained_shared_memory_bytes <= MAX_AMOUNT
                or not 0 < claim.ttl_ms <= MAX_TTL_MS
                or claim.minimum_enforcement not in {"hard", "best_effort", "observe_only"}
                or len(claim.workload_digest) != 64
                or any(c not in "0123456789abcdef" for c in claim.workload_digest)):
            raise LeaseError("invalid bounded lease request")

    def _held(self, dimension: str) -> int:
        total = 0
        if dimension != "memoryBytes":
            return sum(lease.request.resources[dimension]
                       for lease in self.leases.values() if lease.phase != "released")
        for lease in self.leases.values():
            total += lease.request.resources[dimension] if lease.phase != "released" else 0
            declared = lease.request.retained_shared_memory_bytes
            if declared:
                reclaimed = sum(receipt[1] for receipt in self.reclamation_receipts.values()
                                if receipt[3] == lease.lease_id)
                total += declared - reclaimed
        return total

    def admit(self, claim: Claim) -> Lease:
        with self._lock:
            self._validate_claim(claim)
            prior = self.receipts.get(claim.request_id)
            if prior:
                if prior[0] != claim:
                    raise LeaseError("idempotency conflict")
                return self.leases[prior[1]]
            if claim.expected_host_epoch != self.host_epoch:
                raise LeaseError("stale host epoch")
            if claim.expected_revision != self.revision:
                raise LeaseError("revision conflict")
            if self.now_ms > self.capacity_valid_until_ms:
                raise LeaseError("capacity observation expired")
            if len(self.leases) >= MAX_LEASES:
                raise LeaseError("lease history full")
            if self.now_ms >= 9007199254740991 - claim.ttl_ms:
                raise LeaseError("expiry overflow")
            for dimension in DIMENSIONS:
                if ENFORCEMENT_RANK[self.enforcement[dimension]] < ENFORCEMENT_RANK[claim.minimum_enforcement]:
                    raise LeaseError(f"enforcement below requested minimum: {dimension}")
                budget = self.observed[dimension] - self.system_reserve[dimension]
                if budget < 0 or self._held(dimension) > budget - claim.resources[dimension]:
                    raise LeaseError(f"capacity exceeded: {dimension}")
            lease_id = f"host-lease-{self._next_lease}"
            lease = Lease(lease_id, claim, self.host_epoch, 1, self._next_fence,
                          self.now_ms + claim.ttl_ms)
            # Single critical section models one atomic host journal commit.
            self._next_lease += 1
            self._next_fence += 1
            self.leases[lease_id] = lease
            self.receipts[claim.request_id] = (claim, lease_id)
            self.revision += 1
            return lease

    def authorize(self, lease_id: str, *, host_epoch: int, lease_epoch: int,
                  fencing_token: int, task_claim_epoch: int) -> bool:
        with self._lock:
            if any(type(value) is not int for value in
                   (host_epoch, lease_epoch, fencing_token, task_claim_epoch)):
                return False
            lease = self.leases.get(lease_id)
            return bool(lease and lease.phase == "active"
                        and host_epoch == self.host_epoch == lease.host_epoch
                        and lease_epoch == lease.lease_epoch
                        and fencing_token == lease.fencing_token
                        and task_claim_epoch == lease.request.task_claim[2]
                        and self.now_ms < lease.expires_at_ms)

    def renew(self, lease_id: str, *, host_epoch: int, lease_epoch: int,
              fencing_token: int, task_claim_epoch: int, expected_revision: int,
              ttl_ms: int) -> Lease:
        with self._lock:
            lease = self.leases.get(lease_id)
            if lease is None:
                raise LeaseError("unknown host lease")
            if (any(type(value) is not int for value in
                    (host_epoch, lease_epoch, fencing_token, task_claim_epoch,
                     expected_revision, ttl_ms))
                    or host_epoch != self.host_epoch or lease.host_epoch != host_epoch
                    or lease_epoch != lease.lease_epoch or fencing_token != lease.fencing_token
                    or task_claim_epoch != lease.request.task_claim[2]
                    or expected_revision != self.revision or lease.phase != "active"
                    or self.now_ms >= lease.expires_at_ms or not 0 < ttl_ms <= MAX_TTL_MS):
                raise LeaseError("stale or inactive lease renewal")
            if self.now_ms > self.capacity_valid_until_ms:
                raise LeaseError("capacity observation expired")
            for dimension in DIMENSIONS:
                budget = self.observed[dimension] - self.system_reserve[dimension]
                if self._held(dimension) > budget:
                    raise LeaseError(f"capacity no longer available: {dimension}")
            if self.now_ms >= 9007199254740991 - ttl_ms:
                raise LeaseError("expiry overflow")
            lease.lease_epoch += 1
            lease.expires_at_ms = self.now_ms + ttl_ms
            self.revision += 1
            return lease

    def expire_and_fence(self, lease_id: str) -> int:
        with self._lock:
            lease = self.leases.get(lease_id)
            if lease is None:
                raise LeaseError("unknown host lease")
            if self.now_ms < lease.expires_at_ms:
                raise LeaseError("lease has not expired")
            if lease.phase == "active":
                lease.phase = "fencing"
                lease.required_fencing_token = self._next_fence
                self._next_fence += 1
                self.revision += 1
            assert lease.required_fencing_token is not None
            return lease.required_fencing_token

    def confirm_release(self, lease_id: str, *, host_epoch: int, fencing_token: int,
                        effects_drained: bool) -> None:
        with self._lock:
            lease = self.leases[lease_id]
            if (type(host_epoch) is not int or type(fencing_token) is not int
                    or effects_drained is not True
                    or lease.phase != "fencing" or host_epoch != self.host_epoch
                    or lease.host_epoch != host_epoch or fencing_token is None
                    or fencing_token < (lease.required_fencing_token or 0)
                    or fencing_token <= lease.fencing_token):
                raise LeaseError("fence acknowledgement mismatch or undrained effects")
            lease.phase = "released"
            lease.accepted_fencing_token = fencing_token
            lease.effects_drained = True
            self.revision += 1

    def record_retained_allocation(self, allocation_id: str, lease_id: str,
                                   fencing_token: int, byte_count: int) -> None:
        with self._lock:
            lease = self.leases[lease_id]
            if (type(fencing_token) is not int
                    or lease.phase != "released" or lease.accepted_fencing_token != fencing_token
                    or not lease.effects_drained or type(byte_count) is not int
                    or byte_count <= 0 or byte_count > lease.request.retained_shared_memory_bytes):
                raise LeaseError("retained memory is not host-reclaimed")
            current = self.retained.get(allocation_id)
            receipt = (byte_count, lease_id, fencing_token, "retained", byte_count)
            if current:
                if current[1:3] != (lease_id, fencing_token) or current[4] != byte_count:
                    raise LeaseError("allocation receipt conflict")
                return
            original_total = sum(row[4] for row in self.retained.values() if row[1] == lease_id)
            if original_total > lease.request.retained_shared_memory_bytes - byte_count:
                raise LeaseError("retained allocation total exceeds lease declaration")
            self.retained[allocation_id] = receipt
            self.revision += 1

    def confirm_reclamation(self, allocation_id: str, *, host_epoch: int,
                             lease_id: str, fencing_token: int,
                             bytes_reclaimed: int | None = None,
                             report_id: str | None = None) -> None:
        with self._lock:
            row = self.retained.get(allocation_id)
            lease = self.leases.get(lease_id)
            if bytes_reclaimed is not None and (type(bytes_reclaimed) is not int or bytes_reclaimed <= 0):
                raise LeaseError("stale or mismatched reclamation receipt")
            if (type(host_epoch) is not int or type(fencing_token) is not int
                    or row is None or row[1:3] != (lease_id, fencing_token)
                    or host_epoch != self.host_epoch or lease is None
                    or lease.host_epoch != host_epoch or lease.accepted_fencing_token != fencing_token):
                raise LeaseError("stale or mismatched reclamation receipt")
            report_id = report_id or allocation_id
            prior = self.reclamation_receipts.get(report_id)
            amount = (prior[1] if bytes_reclaimed is None and prior is not None
                      else row[0] if bytes_reclaimed is None else bytes_reclaimed)
            receipt = (allocation_id, amount, fencing_token, lease_id, bytes_reclaimed is None)
            if prior:
                if prior != receipt:
                    raise LeaseError("reclamation report ID conflict")
                return
            if row[3] != "retained" or not 0 < receipt[1] <= row[0]:
                raise LeaseError("stale or mismatched reclamation receipt")
            remaining = row[0] - receipt[1]
            self.retained[allocation_id] = (remaining, row[1], row[2],
                                            "retained" if remaining else "reclaimed", row[4])
            self.reclamation_receipts[report_id] = receipt
            self.revision += 1

    def refresh_capacity(self, *, host_epoch: int, observed_at_ms: int,
                         valid_until_ms: int, available: Mapping[str, int]) -> None:
        """Install a newer host observation; never infer it from lease release."""
        with self._lock:
            if (type(host_epoch) is not int or not 1 <= host_epoch <= 9007199254740991
                    or type(observed_at_ms) is not int
                    or not 0 <= observed_at_ms <= 9007199254740991
                    or type(valid_until_ms) is not int
                    or not 0 <= valid_until_ms <= 9007199254740991
                    or host_epoch != self.host_epoch or observed_at_ms < self.now_ms
                    or valid_until_ms <= observed_at_ms
                    or set(available) != set(DIMENSIONS)
                    or any(type(value) is not int or not 0 <= value <= MAX_AMOUNT
                           for value in available.values())):
                raise LeaseError("invalid or stale host capacity observation")
            self.observed = dict(available)
            self.now_ms = observed_at_ms
            self.capacity_valid_until_ms = valid_until_ms
            self.revision += 1

    def advance_epoch(self) -> None:
        with self._lock:
            self.host_epoch += 1
            for lease in self.leases.values():
                if lease.phase != "released":
                    lease.phase = "recovery_hold"
            self.revision += 1
