# SPDX-License-Identifier: MIT
"""Describe candidate partition claims for a caller-authorized selection only."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .ozmapack import _id
from .ozmapack_dependencies import _large_inventory, _owner_limit, dependencies_large
from .ozmapack_requirements import Request, _names, _selection, _summarize, _validated_requests


@dataclass(frozen=True)
class Declaration:
    request: Request
    partition: str | None


@dataclass(frozen=True)
class LeafClaims:
    references: tuple
    allowed: tuple
    denied: tuple
    unspecified: tuple
    missing_requirements: tuple
    missing_partitions: tuple
    unknown_partitions: tuple
    partition_conflict: bool
    owner: str | None

    @property
    def permission_conflict(self):
        return bool(self.allowed and self.denied)


@dataclass(frozen=True)
class CacheProjection:
    package_id: str
    scope: str
    scopes: tuple
    partitions: tuple
    supported: bool
    declarations: tuple
    roots: tuple
    leaves: Mapping[str, LeafClaims]
    claims: tuple
    coverage: str = 'supplied requests only'
    authority: str = 'none'


def project_cache_claims(pack, expected_package, declarations, *, scopes, scope, partitions):
    """Project one scope of explicit requirements, without enabling any cache.

    scopes is the caller's supported requirement vocabulary. partitions is a
    sequence of configured names, not quotas. Supply every relevant reference
    for the intended handle. This helper cannot detect omitted declarations.
    Unknowns, disagreements and restrictions emit None for the entire leaf.
    """
    return _project(pack, expected_package, declarations, scopes, scope, partitions, None)


def project_cache_claims_large(pack, expected_package, declarations, *, scopes, scope, partitions,
                               max_blocks, max_edges, max_memberships, max_claims):
    """Opt in to dependencies_large for one complete, caller-authorized selection.

    Supply every relevant owner together, as for project_cache_claims. Each
    leaf/declaration pair consumes one claim, even for repeats and bypasses.
    max_claims is an integer in [0, 65536]. No sampling or partial results.
    Traversal and validation precede the claim count. No cache is enabled.
    """
    limits = (max_blocks, max_edges, max_memberships, max_claims)
    return _project(pack, expected_package, declarations, scopes, scope, partitions, limits)


def project_cache_claims_many(pack, expected_package, declarations, *, scopes, scope, partitions,
                              max_owners, max_blocks, max_edges, max_memberships, max_claims):
    """Like project_cache_claims_large, with an explicit 1..1152 owner ceiling.

    Supply all owners together. No authority or completeness is inferred.
    """
    limits = (max_blocks, max_edges, max_memberships, max_claims)
    return _project(pack, expected_package, declarations, scopes, scope, partitions, limits,
                    owner_limit=_owner_limit(max_owners))


def _project(pack, expected_package, declarations, scopes, scope, partitions, limits, read_block=None,
             *, owner_limit=128):
    if limits is not None and (type(limits[3]) is not int or not 0 <= limits[3] <= 65536):
        raise ValueError('invalid claim limit')
    _names((scope,))
    if type(partitions) not in (tuple, list) or not 1 <= len(partitions) <= 64:
        raise ValueError('invalid partition names')
    partitions = tuple(partitions)
    names = {_id(name) for name in partitions}
    if len(names) != len(partitions):
        raise ValueError('duplicate partition name')
    if type(declarations) not in (tuple, list) or not 1 <= len(declarations) <= owner_limit:
        raise ValueError('invalid declarations')
    declarations = tuple(declarations)
    for item in declarations:
        if type(item) is not Declaration:
            raise ValueError('invalid partition declaration')
        if item.partition is not None:
            _id(item.partition)
    requests = tuple(d.request for d in declarations)
    if limits is None:
        requests, inv = _selection(pack, expected_package, requests, scopes)
    else:
        requests = _validated_requests(pack, expected_package, requests, scopes, owner_limit=owner_limit)
        blocks, edges, memberships, claims_limit = limits
        pins = [r.pin for r in requests]
        if read_block is None and owner_limit == 128:
            inv = dependencies_large(pack, expected_package, pins, max_blocks=blocks,
                                     max_edges=edges, max_memberships=memberships)
        else:
            inv = _large_inventory(pack, expected_package, pins, blocks, edges, memberships, read_block,
                                   owner_limit=owner_limit)
        if sum(len(b.references) for b in inv.blocks.values() if not b.height) > claims_limit:
            raise ValueError('cache claim limit')
    supported = scope in scopes
    claims, leaves = [], {}
    for key, block in inv.blocks.items():
        if block.height:
            continue
        refs = block.references
        missing = tuple(i for i in refs if requests[i].requirement is None)
        absent = tuple(i for i in refs if declarations[i].partition is None)
        assigned = {declarations[i].partition for i in refs if declarations[i].partition is not None}
        unknown = tuple(i for i in refs if declarations[i].partition is not None
                        and declarations[i].partition not in names)
        if supported:
            view = _summarize(refs, requests, (scope,))['cache'][scope]
            allow, deny, silent = (tuple(view[k]) for k in ('allow', 'deny', 'unspecified'))
        else:
            allow, deny, silent = (), (), refs
        owner = None
        if supported and allow == refs and not absent and not unknown and len(assigned) == 1:
            owner = declarations[refs[0]].partition
        leaves[key] = LeafClaims(refs, allow, deny, silent, missing, absent, unknown,
                                 len(assigned) > 1, owner)
        claims.extend((key, owner) for _ in refs)
    return CacheProjection(inv.package_id, scope, scopes, partitions, supported, declarations, inv.roots,
                           MappingProxyType(leaves), tuple(claims))
