# SPDX-License-Identifier: MIT
"""Offline profile evaluators for the SDK vectors; no runtime guarantees."""

from collections import Counter, defaultdict


class IndexedFixture:
    def __init__(self, unrelated):
        self.graph = {f'other:{i}': True for i in range(unrelated)}
        self.graph.update(grant=True, link=True)
        self.users = defaultdict(set)
        self.active = {}
        self.dependencies = {}
        self.cost = Counter()

    def establish(self, target, required):
        required = set(required)
        obsolete = self.dependencies.get(target, set()) - required
        for dep in obsolete:
            users = self.users.get(dep)
            if users and target in users:
                users.remove(target)
                self.cost['unlink'] += 1
                if not users:
                    del self.users[dep]
        for dep in self.graph:
            self.cost['discovery'] += 1
            if dep in required:
                self.users[dep].add(target)
                self.cost['index'] += 1
        self.dependencies[target] = required
        self.active[target] = all(dep in self.graph and self.graph[dep] for dep in required)

    def dispatch(self, target):
        self.cost['dispatch'] += 1
        return self.active[target]

    def revoke(self, dep):
        self.graph[dep] = False
        for target in self.users[dep]:
            self.cost['invalidate'] += 1
            self.active[target] = False


def verified_keys(claims):
    return {
        (claim["scope"], claim["value"])
        for claim in claims
        if claim["verified"] and claim["scope"] == "example:wwn"
    }


def correlate(identities, claims):
    keys = verified_keys(claims)
    matches = {
        identity["id"]
        for identity in identities
        if keys & verified_keys(identity["claims"])
    }
    if len(keys) > 1 or len(matches) > 1:
        return {"status": "conflicting", "resource": None}
    if not matches:
        return {"status": "unresolved", "resource": None}
    return {"status": "matched", "resource": next(iter(matches))}


def bay_occupants(history, bay, at):
    return sorted(
        record["resource"]
        for record in history
        if record["bay"] == bay
        and record["from"] <= at
        and (record["until"] is None or at < record["until"])
    )


def hottest_group(group, at, missing):
    # Use the latest admitted observation per member; take the hotter value
    # when two observations have the same timestamp.
    members = set(group["members"])
    readings = {}
    for entry in group["readings"]:
        subject = entry["subject"]
        if (subject in members
                and entry["status"] == "observed"
                and entry["unit"] == "Cel"
                and entry["value"] is not None
                and 0 <= at - entry["at"] <= group["max_age"]):
            reading = entry["at"], entry["value"]
            if subject not in readings or reading > readings[subject]:
                readings[subject] = reading
    coverage = "unavailable"
    if readings:
        coverage = "complete" if readings.keys() == members else "partial"
    value = None
    if readings and (coverage == "complete" or missing == "allow-subset"):
        value = max(value for _, value in readings.values())
    return {"coverage": coverage, "value": value, "contributors": sorted(readings)}


def can_switch(preference, offer, *, authorized, seek_generation, prepared_generation, pause_ms,
               same_session, current_grant_active, target_grant_id, position_ms,
               target_position_ms, required_tracks_preserved):
    return (offer['representation'] == preference['upgradeWhenReady']
            and offer['edition'] == preference['edition'] and offer['state'] == 'ready'
            and authorized and prepared_generation == seek_generation
            and same_session and current_grant_active
            and target_grant_id == offer.get('grantId') and bool(target_grant_id)
            and position_ms is not None and position_ms == target_position_ms
            and required_tracks_preserved
            and 0 <= pause_ms <= preference['maxInterruptionMs'])


def admissible_routes(vector):
    eligible = []
    rejected = {}
    for candidate in vector["candidates"]:
        operations = set(candidate["operations"])
        if not set(vector["required_streams"]) <= set(candidate["streams"]):
            rejected[candidate["id"]] = "required-stream"
        elif not operations <= set(vector["granted_operations"]):
            rejected[candidate["id"]] = "grant"
        elif not operations <= set(vector["enforced_operations"]):
            rejected[candidate["id"]] = "aperture"
        else:
            eligible.append(candidate)
    return eligible, rejected


def assess_cleaning(intent, requested_cells, reports):
    requested = set(requested_cells)
    cleaned, blocked = set(), set()
    for report in reports:
        if report['pass'] == intent['pass']:
            cleaned.update(report['cleaned'])
            blocked.update(report['blocked'])
    missing = requested - cleaned
    conflicts = requested & cleaned & blocked
    skipped = missing & blocked
    unobserved = missing - blocked
    result = {'room': intent['room'], 'coverage': 'unknown'}
    if conflicts:
        result['conflicting'] = sorted(conflicts)
    elif not missing:
        result['coverage'] = 'complete'
    elif skipped and cleaned & requested:
        result.update(coverage='partial', skipped=sorted(skipped))
    if unobserved:
        result['unobserved'] = sorted(unobserved)
    facts = dict(recognized=True, full=not conflicts and not missing,
                 mixed=not conflicts and bool(skipped and cleaned & requested))
    return result, facts
