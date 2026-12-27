# SPDX-License-Identifier: MIT
"""Read-only comparison of explicit local OzmaPack pins and leaf declarations."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .ozmapack_dependencies import _large_inventory, _owner_limit, Dependency, dependencies, dependencies_large
from .ozmapack_plan_set import _validate_plan_set, validate_plan_set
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


def exact_plan_coverage_large(pack, expected_package, pins, entries, *, scope, max_entries,
                              max_locations, max_piece_bytes, max_blocks, max_edges,
                              max_memberships) -> PlanCoverage:
    """Require exact leaf coverage of trusted local pins in one collision scope.

    Explicitly budget up to 32768 input entries including repeats. Existing
    slot, location, payload and dependencies_large limits apply. Missing,
    extra or wrong-length declarations raise. This check does not extend
    preparation, scrub or staging limits and grants no authority.
    """
    if type(expected_package) is not str or pack.id != expected_package:
        raise ValueError('wrong package')
    checked = _validate_plan_set(entries, scope, max_entries, max_locations, max_piece_bytes, large=True)
    result = _inventory_coverage(pack, expected_package, pins, scope, checked.plans,
                                 checked.references, max_blocks, max_edges, max_memberships, True)
    if not result.exact:
        raise ValueError('exact plan coverage required')
    return result


def exact_plan_coverage_many(pack, expected_package, pins, entries, *, scope, max_owners,
                             max_entries, max_locations, max_piece_bytes,
                             max_blocks, max_edges, max_memberships):
    """Like exact_plan_coverage_large with an explicit 1..1152 pin ceiling."""
    _owner_limit(max_owners)
    if type(expected_package) is not str or pack.id != expected_package:
        raise ValueError('wrong package')
    checked = _validate_plan_set(entries, scope, max_entries, max_locations, max_piece_bytes, large=True)
    result = _inventory_coverage(pack, expected_package, pins, scope, checked.plans,
                                 checked.references, max_blocks, max_edges, max_memberships, True,
                                 owner_limit=max_owners)
    if not result.exact:
        raise ValueError('exact plan coverage required')
    return result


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
                        max_blocks, max_edges, max_memberships, large, *, owner_limit=128):
    """Internal join of already validated declarations with one local inventory."""
    limits = dict(max_blocks=max_blocks, max_edges=max_edges, max_memberships=max_memberships)
    if owner_limit != 128:
        inventory = _large_inventory(pack, expected_package, pins, owner_limit=owner_limit, **limits)
    elif large:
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
