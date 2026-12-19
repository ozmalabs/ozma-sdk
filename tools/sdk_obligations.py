# SPDX-License-Identifier: MIT
"""Bounded, offline comparisons. Only run in a trusted clean SDK checkout."""
import hashlib
import json
import subprocess
import sys
from copy import deepcopy
from itertools import combinations, product
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CATALOG = 'spec/meta/obligations.json'
SESSION = 'conformance/golden/session-plan-draft-1.json'
APP = 'conformance/golden/application-interaction.json'


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate JSON member')
    return result


def load(path):
    return json.loads((ROOT / path).read_bytes(), object_pairs_hook=unique)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def aperture(fixture=None):
    if fixture is None:
        from profile_reference import IndexedFixture as fixture
    names = ('grant', 'link', 'other:0')
    sets = [subset for n in (1, 2, 3) for subset in combinations(names, n)]
    for before, after, revoked in product(sets, sets, names):
        model = fixture(1)
        model.establish('s', set(before))
        model.establish('s', set(after))
        model.revoke(revoked)
        yield [before, after, revoked], revoked not in after, model.dispatch('s')


def lease():
    from resource_lease import Claim, DIMENSIONS, HostLeaseAuthorityModel, LeaseError
    for age, capacity_age, stale in product((-1, 0, 1), (-1, 0, 1), (False, True)):
        host = HostLeaseAuthorityModel('host', 4, 1, dict.fromkeys(DIMENSIONS, 100),
                                       dict.fromkeys(DIMENSIONS, 0), dict.fromkeys(DIMENSIONS, 'hard'),
                                       now_ms=1000, capacity_valid_until_ms=5000)
        item = host.admit(Claim('req', 4, 1, ('mesh', 'worker'), ('coord', 'task', 7),
                                'a' * 64, dict.fromkeys(DIMENSIONS, 1), 0, 1000))
        host.now_ms = 2000 + age
        host.capacity_valid_until_ms = host.now_ms - capacity_age
        args = dict(host_epoch=4, lease_epoch=item.lease_epoch, fencing_token=item.fencing_token,
                    task_claim_epoch=7)
        def state():
            return {k: v for k, v in vars(host).items() if k != '_lock'}
        before = deepcopy(state())
        expected = [True, 1, 1, False] if age < 0 and capacity_age <= 0 and not stale else [False, True]
        try:
            updated = host.renew(item.lease_id, **args, expected_revision=host.revision - int(stale), ttl_ms=1000)
        except LeaseError:
            actual = [False, state() == before]
        else:
            actual = [True, host.revision - before['revision'], updated.lease_epoch - args['lease_epoch'],
                      host.authorize(item.lease_id, **args)]
        yield [age, capacity_age, stale], expected, actual


def grant():
    from session_plan import check_candidate
    choices = [[], ['control'], ['view'], ['view', 'control']]
    for request, grants in product(choices, repeat=2):
        f = load(SESSION)
        plan = f['admission']['plan']
        direct = plan['alternatives'][0]
        facts = dict(approved_alternative_id='direct', request_id=plan['request_id'], target=direct['target'],
                     route_id=direct['route_id'], interaction=None, observation=plan['observation'],
                     capabilities=f['capabilities'], session_permissions=request.copy(), grants=grants.copy(), now=f['now'])
        expected = (['session_permissions'] if request != ['view'] else [])
        expected += [name for name in ('view', 'control') if (name in grants) != (name == 'view')]
        before = encode([f, facts])
        residuals = check_candidate(f['admission'], **facts)
        yield [request, grants], [expected, True], [[r['requirement'] for r in residuals], before == encode([f, facts])]


def session():
    from session_plan import verification_residuals
    for case in ('fresh', 'missing', 'ack', 'scope', 'stale', 'future', 'early'):
        f = load(SESSION)
        feedback = f['feedback']
        entry = feedback['outcomes'][0]
        evidence = entry['outcome']['evidence']
        if case == 'missing':
            feedback['outcomes'] = []
        elif case == 'ack':
            entry['outcome'] = {'status': 'acknowledged'}
        elif case == 'scope':
            evidence['scope'] = 'fixture:other'
        elif case == 'stale':
            f['now'] = '2026-12-08T04:00:55.000000001Z'
        elif case == 'future':
            evidence['observed_at'] = '2026-12-08T04:00:30.000000001Z'
        elif case == 'early':
            evidence['observed_at'] = '2026-12-08T04:00:24.999999999Z'
        before = encode(f)
        residuals = verification_residuals(feedback, plan=f['admission']['plan'], admitted_alternative_id='direct',
                                           session_id='session:01', admitted_at=f['admitted_at'], now=f['now'])
        yield case, [[] if case == 'fresh' else ['picture'], True], [[r['requirement'] for r in residuals], before == encode(f)]


def application():
    from application_interaction import Application
    f = load(APP)
    for length in (1, 2):
        for values in product((None, 'desk', 'lab'), repeat=length):
            model = Application(deepcopy(f['application']), deepcopy(f['contracts']))
            trace = [dict(f['trace'][2], value=value) for value in values]
            with patch.object(model, 'invoke', wraps=model.invoke) as invoke:
                state, pending = model.replay(trace)
            yield values, [{'selected': values[-1]}, {}, 0], [state, pending, invoke.call_count]


CHECKS = {'aperture.replace': aperture, 'lease.renew': lease, 'grant.exact': grant,
          'session.effect': session, 'application.local': application}


def compare(cases, count):
    vectors, observations = [], []
    failures = []
    for inputs, expected, actual in cases:
        vectors.append([inputs, expected])
        observations.append(actual)
        if encode(actual) != encode(expected):
            failures.append(dict(inputs=inputs, expected=expected, actual=actual))
    if type(count) is not int or count <= 0 or len(vectors) != count or len({encode(v[0]) for v in vectors}) != count:
        raise ValueError('incomplete or duplicate case domain')
    return dict(cases=count, mismatches=len(failures), first_mismatch=failures[0] if failures else None,
                vectors_sha256=hashlib.sha256(encode(vectors)).hexdigest(),
                observations_sha256=hashlib.sha256(encode(observations)).hexdigest())


def snapshot():
    def git(*args):
        return subprocess.check_output(['git', '-C', ROOT, *args], text=True).strip()
    if git('status', '--porcelain', '--untracked-files=normal'):
        raise ValueError('clean SDK checkout required')
    return git('rev-parse', 'HEAD')


def report():
    revision = snapshot()
    catalog = load(CATALOG)
    laws = catalog['laws']
    if catalog['format'] != 'org.ozma.obligations/1' or [law['id'] for law in laws] != list(CHECKS):
        raise ValueError('unexpected obligation inventory')
    paths = {CATALOG, SESSION, APP, 'tools/sdk_obligations.py', 'tools/schema_registry.py', 'spec/registry.json'}
    for law in laws:
        paths.update([law['source'], law['contract']])
    paths.update(p.relative_to(ROOT).as_posix() for p in (ROOT / 'spec/schemas').rglob('*.json'))
    def hashes():
        return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in sorted(paths)}
    sources = hashes()
    results = {law['id']: compare(CHECKS[law['id']](), law['cases']) for law in laws}
    if hashes() != sources or snapshot() != revision:
        raise ValueError('SDK changed during comparison')
    return dict(format='org.ozma.bounded-evidence/1', revision=revision, sources=sources,
                results=results, dispatch_authorized=False)


if __name__ == '__main__':
    result = report()
    print(json.dumps(result, sort_keys=True, indent=2))
    sys.exit(int(any(row['mismatches'] for row in result['results'].values())))
