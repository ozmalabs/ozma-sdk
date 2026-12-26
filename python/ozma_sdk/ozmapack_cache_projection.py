# SPDX-License-Identifier: MIT
"""Describe candidate partition claims for a caller-authorized selection only."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .ozmapack import _id
from .ozmapack_requirements import Request, _names, _selection, _summarize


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
    _names((scope,))
    if type(partitions) not in (tuple, list) or not 1 <= len(partitions) <= 64:
        raise ValueError('invalid partition names')
    partitions = tuple(partitions)
    names = {_id(name) for name in partitions}
    if len(names) != len(partitions):
        raise ValueError('duplicate partition name')
    if type(declarations) not in (tuple, list) or not 1 <= len(declarations) <= 128:
        raise ValueError('invalid declarations')
    declarations = tuple(declarations)
    for item in declarations:
        if type(item) is not Declaration:
            raise ValueError('invalid partition declaration')
        if item.partition is not None:
            _id(item.partition)
    # The landed selection validates the package, requirements and pins, then
    # invokes dependencies with its local-only and bounded traversal checks.
    requests, inv = _selection(pack, expected_package, [d.request for d in declarations], scopes)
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
