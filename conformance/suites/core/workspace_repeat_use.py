# SPDX-License-Identifier: MIT
"""Deterministic offline counters; not transport or host measurements."""
from dataclasses import dataclass, field


@dataclass
class Trace:
    supports_probes: int = 0
    plan_searches: int = 0
    setup_operations: int = 0
    serial_round_trips: int = 0
    effects: int = 0
    restarts: int = 0
    receiver_output: str = ""


@dataclass
class CountedOwner:
    incarnation: str = "proc-incarnation-1"
    receipts: dict[str, str] = field(default_factory=dict)
    effects: int = 0

    def apply_once(self, operation_id: str, expected_incarnation: str) -> str:
        if expected_incarnation != self.incarnation:
            raise ValueError("stale target incarnation")
        if operation_id not in self.receipts:
            self.receipts[operation_id] = f"receipt:{operation_id}"
            self.effects += 1
        return self.receipts[operation_id]


class WorkspaceRepeatUse:
    def __init__(self):
        self.owner = CountedOwner()
        self.remembered_choice = "table"
        self.expected_incarnation = self.owner.incarnation

    def safe_default(self):
        return Trace(setup_operations=1, serial_round_trips=1,
                     receiver_output="default-readable")

    def warm_after_teardown(self):
        return Trace(setup_operations=1, serial_round_trips=1,
                     receiver_output=f"same-remembered-choice:{self.remembered_choice}")

    def after_restart(self):
        choice = self.remembered_choice
        self.owner = CountedOwner(incarnation="proc-incarnation-2")
        self.expected_incarnation = self.owner.incarnation
        return Trace(setup_operations=1, serial_round_trips=1, restarts=1,
                     receiver_output=f"same-remembered-choice:{choice}")

    def active(self):
        return Trace(receiver_output="same-active-session")

    def unrelated_edit(self):
        return Trace(serial_round_trips=1, receiver_output="same-choice")

    def incompatible_change(self):
        return Trace(plan_searches=1, setup_operations=1, serial_round_trips=2,
                     receiver_output="explicit-gap-no-effect")

    def lost_reply(self):
        trace = Trace(serial_round_trips=2)
        receipt = self.owner.apply_once("operation-1", self.expected_incarnation)
        self.assert_same = self.owner.apply_once("operation-1", self.expected_incarnation)
        assert receipt == self.assert_same
        trace.effects = self.owner.effects
        trace.receiver_output = f"one-correlated-receipt:{receipt}"
        return trace

    def unsafe_to_try(self):
        self.owner.incarnation = "proc-incarnation-reused"
        trace = Trace(serial_round_trips=1)
        try:
            self.owner.apply_once("unsafe-operation", self.expected_incarnation)
        except ValueError:
            trace.receiver_output = "refused-stale-target"
        else:
            raise AssertionError("stale incarnation was allowed to act")
        return trace
