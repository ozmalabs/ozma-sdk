# SPDX-License-Identifier: MIT
"""Read-only, conditional evidence for one pinned OzmaPack v1 block."""

from dataclasses import dataclass
from itertools import combinations
from math import comb
import re

from .ozmapack import _require


@dataclass(frozen=True)
class Block:
    point: str
    revision: str
    digest: str
    logical_size: int
    height: int


def identify(pack, key, *, at, expected, path=(), rep='native'):
    """Resolve a root or child-index path locally. No provider fallback or copy claim."""
    _require(pack.blocks is None and (pack.volume is None or pack.volume.provider is None),
             'external block resolution disabled')
    _digest(at)
    _digest(expected)
    r = pack.resolve(key, rep, at=at)
    _require(r.revision == expected, 'revision mismatch')
    _require(type(path) is tuple and len(path) <= r.height, 'invalid block path')
    digest, size, height = r.root, r.size, r.height
    for index in path:
        children = pack._block(digest, size, height)
        _require(type(index) is int and 0 <= index < len(children), 'invalid child index')
        digest, size = children[index]
        height -= 1
    _digest(digest)
    pack._block(digest, size, height)
    return Block(at, expected, digest, size, height)


@dataclass(frozen=True)
class Binding:
    """Current scoped storage identity and its complete overlapping loss domains."""
    identity: str
    incarnation: str
    domains: tuple | None
    evidence: str
    source: str
    observed: int
    expires: int


@dataclass(frozen=True)
class Fragment:
    group: str  # unique immutable encoding instance, including transform parameters
    codec: str
    k: int
    n: int
    index: int
    digest: str


@dataclass(frozen=True)
class Observation:
    block: Block
    binding: str
    incarnation: str
    slot: str
    role: str  # durable or cache
    state: str  # verified, unavailable or unknown
    evidence: str
    source: str
    observed: int
    expires: int
    fragment: Fragment | None  # explicit None attests a complete copy


def _label(value):
    _require(type(value) is str and 0 < len(value) <= 256 and value == value.strip()
             and value.isprintable(), 'invalid scoped identity')


def _digest(value):
    _require(type(value) is str and len(value) == 64 and re.fullmatch('[0-9a-f]{64}', value),
             'invalid digest')


def _time(value):
    _require(type(value) is int and 0 <= value < 2**63, 'invalid time')


def _recover(rows, failed):
    groups = {}
    for obs, binding in rows:
        if not failed.isdisjoint(binding.domains):
            continue
        part = obs.fragment
        if part is None:
            return True
        indices = groups.setdefault(part.group, set())
        indices.add(part.index)
        if len(indices) >= part.k:
            return True
    return False


def assess(pack, key, *, at, expected, bindings, observations, now, losses, path=(), rep='native'):
    """Check every loss set up to losses against supplied, authorized attestations.

    A gap is a witness of insufficient evidence, never proof of data loss.
    Current topology, completeness of dependency labels and verification of
    each encoding instance are caller responsibilities. No codecs or probes.
    """
    _time(now)
    _require(type(losses) is int and 0 <= losses <= 8, 'invalid loss budget')
    _require(type(bindings) is tuple and len(bindings) <= 128 and type(observations) is tuple
             and len(observations) <= 128, 'evidence bound')
    target = identify(pack, key, at=at, expected=expected, path=path, rep=rep)
    evidence = set()

    def fresh(row):
        for label in (row.evidence, row.source, row.incarnation):
            _label(label)
        _require(row.evidence not in evidence, 'duplicate evidence ID')
        evidence.add(row.evidence)
        _time(row.observed)
        _time(row.expires)
        _require(row.observed < row.expires, 'invalid validity interval')
        return row.observed <= now < row.expires

    current = {}
    for binding in bindings:
        _require(type(binding) is Binding, 'invalid binding')
        _label(binding.identity)
        _require(binding.identity not in current, 'ambiguous binding')
        domains = binding.domains
        if domains is not None:
            _require(type(domains) is tuple and 1 <= len(domains) <= 16, 'invalid domains')
            for domain in domains:
                _label(domain)
            _require(len(set(domains)) == len(domains), 'duplicate domain')
        current[binding.identity] = (binding, fresh(binding))

    durable, cache, excluded = [], [], []
    slots, groups, fragments = set(), {}, {}
    for obs in observations:
        _require(type(obs) is Observation and type(obs.block) is Block, 'invalid observation')
        for value in (obs.block.point, obs.block.revision, obs.block.digest):
            _digest(value)
        for label in (obs.binding, obs.slot, obs.role, obs.state):
            _label(label)
        _require(obs.role in ('durable', 'cache') and obs.state in ('verified', 'unknown', 'unavailable'),
                 'invalid observation state or role')
        _require(type(obs.block.logical_size) is int and type(obs.block.height) is int
                 and obs.block == target, 'wrong block or point')
        valid = fresh(obs)
        slot = (obs.binding, obs.incarnation, obs.slot)
        _require(slot not in slots, 'ambiguous slot')
        slots.add(slot)
        part = obs.fragment
        if part is not None:
            _require(type(part) is Fragment, 'invalid fragment')
            _label(part.group)
            _label(part.codec)
            _digest(part.digest)
            _require(all(type(i) is int for i in (part.k, part.n, part.index))
                     and 1 <= part.k <= part.n <= 256 and 0 <= part.index < part.n, 'invalid coding parameters')
            spec = (part.codec, part.k, part.n)
            _require(groups.setdefault(part.group, spec) == spec, 'conflicting coding group')
            pair = (part.group, part.index)
            _require(fragments.setdefault(pair, part.digest) == part.digest, 'conflicting fragment identity')

        binding, live = current.get(obs.binding, (None, False))
        if not valid:
            reason = 'outside validity interval'
        elif obs.state != 'verified':
            reason = obs.state
        elif not live or binding.incarnation != obs.incarnation:
            reason = 'missing, stale or replaced binding'
        elif obs.role == 'cache':
            cache.append((obs, binding))
            continue
        elif binding.domains is None:
            reason = 'unknown failure domains'
        else:
            durable.append((obs, binding))
            continue
        excluded.append((obs, reason))

    domains = sorted({d for _, binding in durable for d in binding.domains})
    depth = min(losses, len(domains))
    _require(len(domains) <= 64 and sum(comb(len(domains), n) for n in range(depth + 1)) <= 4096,
             'failure scenario bound')
    checked, gap = 0, None
    for n in range(depth + 1):
        for failed in combinations(domains, n):
            checked += 1
            if not _recover(durable, frozenset(failed)):
                gap = failed
                break
        if gap is not None:
            break
    return dict(block=target, as_of=now, requested_losses=losses, domains=tuple(domains), durable=tuple(durable),
                cache=tuple(cache), excluded=tuple(excluded), checked=checked, first_gap=gap,
                recovery='supported' if gap != () else 'unproven',
                survival='supported' if gap is None else 'unproven')


def assess_scenarios(pack, expected_package, requests, *, scopes, index, bindings, observations,
                     now, losses, path=()):
    """Compare named simultaneous losses for one selected pin and child path.

    All indexes refer to the supplied selection. A shared digest does not
    transfer evidence. No aggregate policy or coverage decision is made.
    """
    from .ozmapack_requirements import _selection, _summarize

    requests, inventory = _selection(pack, expected_package, requests, scopes)
    _require(type(index) is int and 0 <= index < len(requests), 'invalid request index')
    pin = requests[index].pin
    counts = assess(pack, pin.resource, at=pin.generation, expected=pin.revision, rep=pin.representation,
                    path=path, bindings=bindings, observations=observations, now=now, losses=losses)
    block = counts['block']
    dependency = inventory.blocks.get(block.digest)
    _require(dependency is not None and index in dependency.references
             and (dependency.height, dependency.logical_bytes) == (block.height, block.logical_size),
             'inconsistent block dependency')
    selected = tuple(i for i in dependency.references if requests[i].pin == pin)
    other = tuple(i for i in dependency.references if requests[i].pin != pin)
    declarations = _summarize(selected, requests, scopes)
    domains = set(counts['domains'])
    named = []
    for clause in declarations['survival']:
        failed = clause['simultaneous_losses']
        unknown = tuple(d for d in failed if d not in domains)
        supported = not unknown and _recover(counts['durable'], frozenset(failed))
        named.append(dict(**clause, unknown_domains=unknown,
                          survival='supported' if supported else 'unproven'))
    return dict(package_id=inventory.package_id, index=index, path=path, requests=requests,
                selected=selected, other_references=other, cache_scopes=scopes,
                declarations=declarations, shared_declarations=_summarize(dependency.references, requests, scopes),
                named=tuple(named), count_assessment=counts,
                coverage='supplied requests, selected pin and block only', authority='none')
