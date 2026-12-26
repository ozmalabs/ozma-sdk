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
    _limits(bindings, observations, now, losses, 128)
    target = identify(pack, key, at=at, expected=expected, path=path, rep=rep)
    rows = _validated({target.digest: target}, bindings, observations, now)
    return _counts(target, rows[target.digest], now, losses)


def _limits(bindings, observations, now, losses, maximum):
    _time(now)
    _require(type(losses) is int and 0 <= losses <= 8, 'invalid loss budget')
    _require(type(bindings) is tuple and len(bindings) <= 128 and type(observations) is tuple
             and len(observations) <= maximum, 'evidence bound')


def _validated(targets, bindings, observations, now):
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

    rows = {digest: ([], [], []) for digest in targets}
    slots, groups, fragments = set(), {}, {}
    for obs in observations:
        _require(type(obs) is Observation and type(obs.block) is Block, 'invalid observation')
        for value in (obs.block.point, obs.block.revision, obs.block.digest):
            _digest(value)
        for label in (obs.binding, obs.slot, obs.role, obs.state):
            _label(label)
        _require(obs.role in ('durable', 'cache') and obs.state in ('verified', 'unknown', 'unavailable'),
                 'invalid observation state or role')
        target = targets.get(obs.block.digest)
        _require(type(obs.block.logical_size) is int and type(obs.block.height) is int
                 and obs.block == target, 'wrong block or point')
        durable, cache, excluded = rows[target.digest]
        _require(len(durable) + len(cache) + len(excluded) < 128, 'block evidence bound')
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
            spec = (target.digest, part.codec, part.k, part.n)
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
    return rows


def _counts(target, rows, now, losses, *, budget=None, clauses=0):
    durable, cache, excluded = rows
    domains = sorted({d for _, binding in durable for d in binding.domains})
    depth = min(losses, len(domains))
    scenarios = sum(comb(len(domains), n) for n in range(depth + 1))
    _require(len(domains) <= 64 and scenarios <= 4096, 'failure scenario bound')
    if budget is not None:
        budget[0] -= (scenarios + clauses) * max(1, len(durable))
        _require(budget[0] >= 0, 'resource scenario work bound')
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
    return dict(package_id=inventory.package_id, index=index, path=path, requests=requests,
                selected=selected, other_references=other, cache_scopes=scopes,
                declarations=declarations, shared_declarations=_summarize(dependency.references, requests, scopes),
                named=_named(counts, declarations), count_assessment=counts,
                coverage='supplied requests, selected pin and block only', authority='none')


def _named(counts, declarations):
    domains = set(counts['domains'])
    named = []
    for clause in declarations['survival']:
        failed = clause['simultaneous_losses']
        unknown = tuple(d for d in failed if d not in domains)
        supported = not unknown and _recover(counts['durable'], frozenset(failed))
        named.append(dict(**clause, unknown_domains=unknown,
                          survival='supported' if supported else 'unproven'))
    return tuple(named)


def assess_destination(pack, expected_package, request, *, scopes, destinations, bindings,
                       observations, now, losses, path=()):
    """Assess a caller-selected subset of one pinned block's evidence.

    destinations is a nonempty tuple of exact (binding, incarnation, slot)
    triples. The caller owns their meaning. No placement or removal authority.
    """
    from .ozmapack_dependencies import Pin
    from .ozmapack_requirements import Request, _check, _names, _summarize

    _require(type(expected_package) is str and pack.id == expected_package, 'wrong package')
    _require(not pack.db.in_transaction, 'committed local package required')
    _require(type(request) is Request and type(request.pin) is Pin, 'invalid request')
    _names(scopes)
    if request.requirement is not None:
        _check(request.requirement, scopes)
    declarations = _summarize((0,), (request,), scopes)
    _require(type(destinations) is tuple and 1 <= len(destinations) <= 128, 'destination count')
    selected = set()
    for identity in destinations:
        _require(type(identity) is tuple and len(identity) == 3, 'invalid destination')
        for value in identity:
            _label(value)
        _require(identity not in selected, 'duplicate destination')
        selected.add(identity)

    # Validate even the rows outside the selection. Filtering first could
    # hide conflicting slots, coding parameters or a different pinned block.
    pin = request.pin
    combined = assess(pack, pin.resource, at=pin.generation, expected=pin.revision,
                      rep=pin.representation, path=path, now=now, losses=losses,
                      bindings=bindings, observations=observations)
    matched = {(o.binding, o.incarnation, o.slot): i for i, o in enumerate(observations)}
    missing = tuple(key for key in destinations if key not in matched)
    indexes = tuple(i for key, i in matched.items() if key in selected)
    # Reuse only validated rows. Recompute domains and every scenario so that
    # a source-only label cannot become a known destination failure domain.
    rows = tuple(tuple(pair for pair in combined[k]
                       if (pair[0].binding, pair[0].incarnation, pair[0].slot) in selected)
                 for k in ('durable', 'cache', 'excluded'))
    destination = _counts(combined['block'], rows, now, losses)
    return dict(package_id=pack.id, request=request, path=path, cache_scopes=scopes,
                declarations=declarations, destinations=destinations, missing=missing,
                observation_indexes=indexes, bindings=bindings, observations=observations,
                combined=dict(count_assessment=combined, named=_named(combined, declarations)),
                destination=dict(count_assessment=destination, named=_named(destination, declarations)),
                coverage='one pinned block and supplied observations only', authority='none')


def assess_resource(pack, expected_package, request, *, scopes, bindings, observations,
                    now, losses, unsupported=()):
    """Assess one committed stored tree. No catalog, bootstrap or policy verdict.

    unsupported names in-tree digests for which the caller cannot supply
    qualified observations. Missing evidence never implies a durable copy.
    """
    from .ozmapack_requirements import _selection, _summarize

    _limits(bindings, observations, now, losses, 8192)
    _require(type(unsupported) is tuple and len(unsupported) <= 8192, 'unsupported list bound')
    requests, inventory = _selection(pack, expected_package, (request,), scopes)
    pin = request.pin
    declarations = _summarize((0,), requests, scopes)
    targets = {digest: Block(pin.generation, pin.revision, digest, dep.logical_bytes, dep.height)
               for digest, dep in inventory.blocks.items()}
    skipped = set()
    for digest in unsupported:
        _digest(digest)
        _require(digest in targets and digest not in skipped, 'invalid unsupported block')
        skipped.add(digest)
    rows = _validated(targets, bindings, observations, now)
    blocks = {}
    budget = [1_000_000]
    gaps = [[] for _ in declarations['survival']]
    recovery_gaps, count_gaps = [], []
    for digest, target in targets.items():
        counts = _counts(target, rows[digest], now, losses, budget=budget, clauses=len(gaps))
        named = _named(counts, declarations)
        if digest in skipped:
            _require(not any(rows[digest]), 'unsupported block has observations')
            status = 'unsupported'
        elif not any(rows[digest]):
            status = 'missing'
        elif not counts['durable']:
            status = 'no eligible durable evidence'
        else:
            status = 'observed'
        if counts['recovery'] != 'supported':
            recovery_gaps.append(digest)
        if counts['survival'] != 'supported':
            count_gaps.append(digest)
        for i, scenario in enumerate(named):
            if scenario['survival'] != 'supported':
                gaps[i].append(digest)
        blocks[digest] = dict(kind='branch' if target.height else 'leaf', evidence=status,
                              count_assessment=counts, named=named)

    def result(missing):
        return 'unproven' if missing else 'supported'

    named = tuple(dict(**clause, survival=result(missing), gaps=tuple(missing))
                  for clause, missing in zip(declarations['survival'], gaps))
    return dict(package_id=inventory.package_id, request=request, root=inventory.roots[0],
                as_of=now, requested_losses=losses, cache_scopes=scopes, declarations=declarations,
                blocks=blocks, recovery=result(recovery_gaps), recovery_gaps=tuple(recovery_gaps),
                count_survival=result(count_gaps), count_gaps=tuple(count_gaps), named=named,
                coverage='one pinned stored tree only; excludes catalog and bootstrap', authority='none')
