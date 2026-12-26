# SPDX-License-Identifier: MIT
"""Read-only comparison of explicit local OzmaPack pins and leaf declarations."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .ozmapack_dependencies import Dependency, dependencies, dependencies_large
from .ozmapack_plan_set import validate_plan_set
from .ozmapack_reader import _label


@dataclass(frozen=True)
class PlanCoverage:
    package_id: str
    scope: str
    pins: tuple
    roots: tuple
    leaves: Mapping[str, Dependency]  # references index pins
    branches: Mapping[str, Dependency]  # outside leaf coverage
    plan_entries: Mapping[str, tuple]  # indexes into the submitted declarations
    missing: tuple
    extra: tuple
    mismatched: Mapping[str, tuple]  # digest -> (required bytes, declared bytes)

    @property
    def exact(self):
        """Exact leaf-plan match for this selection only; no authority implied."""
        return not (self.missing or self.extra or self.mismatched)


def plan_coverage(pack, expected_package, pins, entries, *, scope, max_blocks=8192,
                  max_edges=65536, max_memberships=65536) -> PlanCoverage:
    """Check caller-authorized pins in a trusted, stable local catalog.

    Pass all declarations as ordered (digest, LeafPlan) pairs. Invalid plans
    raise; an empty list or tuple reports all selected leaves missing. Extra
    IDs are never looked up. Catalog, bootstrap and branch data require
    separate handling. No provider, policy, reservation or availability check.
    """
    return _coverage(pack, expected_package, pins, entries, scope, max_blocks, max_edges, max_memberships, False)


def plan_coverage_large(pack, expected_package, pins, entries, *, scope, max_blocks,
                        max_edges, max_memberships) -> PlanCoverage:
    """Compare one complete selection using explicit dependencies_large traversal budgets.

    Plan limits and collision checks are identical to plan_coverage. A budget
    failure raises; no partial coverage is returned. No authority is implied.
    """
    return _coverage(pack, expected_package, pins, entries, scope, max_blocks, max_edges, max_memberships, True)


def _coverage(pack, expected_package, pins, entries, scope, max_blocks, max_edges, max_memberships, large):
    if type(expected_package) is not str or pack.id != expected_package:
        raise ValueError('wrong package')
    if type(entries) not in (list, tuple):
        raise ValueError('expected plan entries')
    if entries:
        checked = validate_plan_set(entries, scope=scope)
        plans, indexes = checked.plans, checked.references
    else:
        # validate_plan_set deliberately requires a nonempty preparation batch.
        _label(scope)
        plans, indexes = {}, MappingProxyType({})
    return _inventory_coverage(pack, expected_package, pins, scope, plans, indexes,
                               max_blocks, max_edges, max_memberships, large)


def _inventory_coverage(pack, expected_package, pins, scope, plans, indexes,
                        max_blocks, max_edges, max_memberships, large):
    """Internal join of already validated declarations with one local inventory."""
    limits = dict(max_blocks=max_blocks, max_edges=max_edges, max_memberships=max_memberships)
    if large:
        inventory = dependencies_large(pack, expected_package, pins, **limits)
    else:
        inventory = dependencies(pack, pins, **limits)
    leaves, branches = {}, {}
    for key, block in inventory.blocks.items():
        if block.height:
            branches[key] = block
        else:
            leaves[key] = block
    missing = tuple(key for key in leaves if key not in plans)
    extra = tuple(key for key in plans if key not in leaves)
    mismatched = {key: (block.logical_bytes, plans[key].length) for key, block in leaves.items()
                  if key in plans and block.logical_bytes != plans[key].length}
    return PlanCoverage(inventory.package_id, scope, inventory.pins, inventory.roots,
                        MappingProxyType(leaves), MappingProxyType(branches), indexes,
                        missing, extra, MappingProxyType(mismatched))
