# SPDX-License-Identifier: MIT
"""Opt-in consumer of Ozagia's disposable HTTP/socket fixtures. No live models.

Run with the provider's test interpreter, jsonschema and PYTHONPATH=src:tests
from a reviewed Ozagia checkout. Never direct this at a running installation.
"""
import ast
import json
from pathlib import Path
import threading
from urllib.parse import urlencode

from jsonschema import Draft202012Validator as Validator
from agent_harness import service, tmp, wait_for  # noqa: F401 -- pytest fixtures
from test_console_runs import call_api, console, sse_events, token_console  # noqa: F401
import test_console_run_policy as policy
from test_console_run_policy import oidc_console  # noqa: F401
from test_console import _graph
from ozagia.config import state_path
from ozagia.core.outcomes import OutcomeStore
from ozagia.research.graph import ResearchGraph


ROOT = Path(__file__).resolve().parents[1] / 'spec/contracts'
routes = json.loads((ROOT / 'ozagia-console-web-draft-1.json').read_text())['routes']
operations = json.loads((ROOT / 'ozagia-console-draft-1.json').read_text())['operations']


def test_console_inventory():
    """Source drift alarm only; the provider HTTP tests establish actual behavior."""
    tree = ast.parse(Path(console.__file__).read_text())
    observed = {('GET', path) for path in console._ROUTES}
    for block in ast.walk(tree):
        if not isinstance(block, ast.FunctionDef) or block.name not in ('_handle', '_handle_mutation_post'):
            continue
        method = 'GET' if block.name == '_handle' else 'POST'
        for node in ast.walk(block):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value.startswith('/api/') and not node.value.endswith('/'):
                    observed.add((method, node.value))
    residuals = json.loads((ROOT.parents[1] / 'conformance/golden/ozagia-console-residuals.json').read_text())
    unbound = {(verb, '/api/' + suffix) for verb in ('GET', 'POST')
               for group in residuals[verb].values() for suffix in group}
    mapped = {(r['method'], r['path']) for r in routes.values()}
    assert not mapped & unbound
    assert mapped | unbound == observed


def test_console_service(token_console, service):
    def call(name, args=None, *, rejection=None, anonymous=False):
        args = args or {}
        op, route = operations[name], routes[name]
        Validator(op['input']).validate(args)
        post = route['method'] == 'POST'
        suffix = '?' + urlencode(args) if args and not post else ''
        status, headers, raw = call_api(
            token_console, route['method'], route['path'] + suffix,
            cookies=None if anonymous else {console.COOKIE_NAME: token_console.state.token},
            headers={'Origin': f'http://127.0.0.1:{token_console.port}'},
            body=args if post else None,
        )
        if rejection:
            assert status == rejection and json.loads(raw)['ok'] is False
            return
        assert status == route['status'], (name, status)
        if route['response'] == 'snapshot-sse':
            assert headers.get_content_type() == 'text/event-stream'
            frames = sse_events(raw)
            for event, data in frames:
                Validator(op['output']).validate({'event': event, 'data': data})
                if event == 'snapshot':
                    assert data['session'] == args['id']
            assert frames[0][0] == 'snapshot' and frames[-1][0] == 'end'
            return
        assert headers.get_content_type() == 'application/json'
        value = json.loads(raw)
        Validator(op['output']).validate(value)
        return value

    call('runs', rejection=401, anonymous=True)
    for name in ('session', 'settings', 'status', 'projects', 'runs', 'requests'):
        call(name)
    call('projects', {'project_id': 'proj'})
    call('graph', rejection=404)
    call('research', {'investigation': 'missing'}, rejection=404)
    call('goal', {'project_id': 'proj', 'intent_id': 'missing'}, rejection=404)
    state_path(service.root, 'graph.json').write_text(json.dumps(_graph()))
    call('graph', {'aperture': 'architecture', 'depth': 1})
    ResearchGraph.create('Synthetic example?', root=service.root, investigation_id='example')
    call('research', {'investigation': 'example'})
    store = OutcomeStore(service.root, actor='sdk-test')
    store.submit_intent('Synthetic goal', intent_id='example', idempotency_key='seed')
    call('goal', {'project_id': 'proj', 'intent_id': 'example'})
    body = {'request': 'Synthetic SDK example', 'idempotency_key': 'sdk-probe-1'}
    assert call('preview', body)['available'] and service.turns.count() == 0
    session = call('submit', body)['session']
    wait_for(lambda: service.turns.count(session) == 1)
    assert call('run', {'id': session})['session'] == session
    assert call('submit', body)['replayed'] and service.turns.count() == 1
    timer = threading.Timer(0.4, lambda: service.turns.finish(session))
    timer.start()
    try:
        call('events', {'id': session})
    finally:
        timer.join()
    service.wait_idle()
    second = call('submit', body | {'idempotency_key': 'sdk-probe-2'})['session']
    wait_for(lambda: service.turns.count(second) == 1)
    assert call('cancel', {'session': second})['cancelled']


def test_reviewed_request(oidc_console, service):
    policy.set_runs_preset(service.root, 'team')
    for name, role in [('alice', 'contributor'), ('bob', 'approver')]:
        policy.access.grant(service.root, policy.ISSUER, name, policy.PROJECT, role)
    alice = oidc_console.state.oidc.sign_in('alice')
    bob = oidc_console.state.oidc.sign_in('bob')

    def post(name, actor, body, rejection=None):
        Validator(operations[name]['input']).validate(body)
        status, _, raw = policy.post(oidc_console, *actor, routes[name]['path'], body)
        if rejection:
            assert status == rejection
            return
        assert status == routes[name]['status']
        result = json.loads(raw)
        Validator(operations[name]['output']).validate(result)
        return result

    for action in ('withdraw', 'decide'):
        body = policy.key('Simulated review: ' + action)
        post('preview', (alice[0], None), body, rejection=403)
        assert post('preview', alice, body)['requires'] == 'approver'
        rid = post('submit', alice, body)['request']['id']
        assert not service.turns.count()
        if action == 'withdraw':
            post(action, bob, {'id': rid}, rejection=403)
            post(action, alice, {'id': rid})
        else:
            status, _, raw = policy.get(oidc_console, bob[0], routes['requests']['path'])
            assert status == 200
            rows = json.loads(raw)['requests']
            row = next(item for item in rows if item['id'] == rid)
            decision = {'id': rid, 'decision': 'approve', 'binding_digest': row['digests']['approve']}
            post(action, bob, decision | {'binding_digest': '0' * 64}, rejection=409)
            assert not service.turns.count()
            session = post(action, bob, decision)['run_session']
            wait_for(lambda: service.turns.count(session) == 1)
            service.turns.finish(session)
            service.wait_idle()
