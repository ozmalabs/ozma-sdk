# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from terminal_graph import (Unsupported, alacritty_replacement, filter_program_output, indication,
                            credential_plan, request_resize, resolve_size, resolve_style, route_clipboard, ssh_replacement,
                            substitution, tmux_checksum, tmux_layout_leaves, tmux_layout_panes,
                            tmux_replacement, verify)

FIXTURES = ROOT / 'conformance/roundtrip/fixtures'
RED, WHITE = '#b00000', '#ffffff'


class TerminalGraph(unittest.TestCase):
    def setUp(self):
        self.graph = verify(json.loads((FIXTURES / 'terminal-graph.json').read_text()))

    def test_production_style_in_every_presentation(self):
        for view in ('v.web', 'v.laptop'):
            result = resolve_style(self.graph, view, 'db1.shell')
            self.assertEqual(result['status'], 'applied')
            self.assertEqual(result['applied']['background'], RED)
            self.assertEqual(result['applied']['font'], 'Comic Sans MS')
            self.assertEqual(result['applied']['cursor'], 'block')
            # The user's dark background lost to organisation policy, visibly.
            self.assertEqual(result['overridden'], ['background'])

    def test_program_cannot_remove_required_background(self):
        rendered, requests = filter_program_output(b'ls\x1b]11;#000000\x07\r\n')
        self.assertEqual(rendered, b'ls\r\n')
        result = resolve_style(self.graph, 'v.web', 'db1.shell', requests)
        self.assertEqual(result['applied']['background'], RED)

    def test_program_colour_applies_without_policy(self):
        graph = copy.deepcopy(self.graph)
        graph['styles'] = []
        _, requests = filter_program_output(b'\x1b]11;#002b36\x1b\\')
        result = resolve_style(graph, 'v.web', 'db1.shell', requests)
        self.assertEqual(result['applied'], {'background': '#002b36', 'foreground': WHITE})

    def test_missing_font_degrades_but_keeps_marker(self):
        result = resolve_style(self.graph, 'v.phone', 'db1.shell')
        self.assertEqual(result['status'], 'degraded')
        self.assertEqual(result['degraded'], ['font'])
        self.assertEqual(result['applied']['background'], RED)
        self.assertNotIn('font', result['applied'])

    def test_required_marker_uses_declared_alternative(self):
        result = resolve_style(self.graph, 'v.wall', 'db1.shell')
        self.assertEqual(result['applied'], {'banner': 'PRODUCTION'})
        self.assertIn('background', result['degraded'])

    def test_required_marker_without_alternative_refuses(self):
        graph = copy.deepcopy(self.graph)
        graph['styles'][0]['intents'][0]['alternatives'] = []
        self.assertEqual(resolve_style(graph, 'v.wall', 'db1.shell')['status'], 'refused')

    def test_unreadable_colours(self):
        graph = copy.deepcopy(self.graph)
        graph['styles'][0]['intents'][1]['value'] = '#a00000'
        result = resolve_style(graph, 'v.web', 'db1.shell')
        self.assertEqual(result['applied']['foreground'], WHITE)
        self.assertIn('foreground', result['degraded'])
        graph['styles'][0]['intents'][1]['strength'] = 'required'
        self.assertEqual(resolve_style(graph, 'v.web', 'db1.shell')['status'], 'refused')

    def test_styles_select_by_attributes(self):
        graph = copy.deepcopy(self.graph)
        graph['endpoints'][0]['attributes']['environment'] = 'staging'
        result = resolve_style(graph, 'v.web', 'db1.shell')
        self.assertEqual(result['applied']['background'], '#1e1e1e')

    def test_size_policy_and_indication(self):
        self.assertEqual(resolve_size(self.graph, 'db1.main'), {'cols': 80, 'rows': 24})
        graph = copy.deepcopy(self.graph)
        graph['sessions'][0]['sizePolicy'] = 'latest'
        self.assertEqual(resolve_size(graph, 'db1.main'), {'cols': 80, 'rows': 24})
        graph['presentations'][0]['lastActive'] = 99
        self.assertEqual(resolve_size(graph, 'db1.main'), {'cols': 120, 'rows': 40})
        full = indication(self.graph, 'db1.main', may_inspect=True)
        self.assertEqual([p['id'] for p in full['presentations']], ['v.web', 'v.laptop', 'v.phone', 'v.wall'])
        self.assertEqual(indication(self.graph, 'db1.main', may_inspect=False),
                         {'count': 4, 'inputCapable': True})

    def test_resize_admission(self):
        self.assertEqual(request_resize(self.graph, 'v.wall', {'cols': 20, 'rows': 5}),
                         {'status': 'denied', 'reason': 'observe-only'})
        self.assertEqual(resolve_size(self.graph, 'db1.main'), {'cols': 80, 'rows': 24})
        admitted = request_resize(self.graph, 'v.laptop', {'cols': 60, 'rows': 20})
        self.assertEqual(admitted, {'status': 'admitted', 'size': {'cols': 60, 'rows': 20}})
        graph = copy.deepcopy(self.graph)
        graph['sessions'][0].update(sizePolicy='fixed', fixedSize={'cols': 100, 'rows': 30}, sizeOwner='v.web')
        verify(graph)
        self.assertEqual(request_resize(graph, 'v.laptop', {'cols': 60, 'rows': 20})['reason'], 'not-size-owner')

    def test_escape_permissions(self):
        title = b'\x1b]2;owned\x07'
        self.assertEqual(filter_program_output(title)[0], b'')
        # Permitted titles are re-emitted with the standard ST terminator.
        self.assertEqual(filter_program_output(title, {'title'})[0], b'\x1b]2;owned\x1b\\')

    def test_transport_substitution_is_declared(self):
        ssh, mosh = self.graph['transports']
        changes = {c['property']: c['to'] for c in substitution(ssh, mosh)}
        self.assertEqual(changes, {'kind': 'screen-state', 'roaming': True,
                                   'localEcho': 'predictive', 'scrollback': 'not-carried'})
        changes = {c['property'] for c in substitution(ssh, mosh | {'auth': ssh['auth'] | {'credentials': ['c.deploy-key']}})}
        self.assertIn('auth', changes)

    def test_graph_integrity(self):
        for mutate, reason in (
            (lambda g: g['sessions'][0]['windows'][0]['panes'][0].update(endpoint='missing'), 'names no endpoint'),
            (lambda g: g['presentations'][1].update(lastActive=g['presentations'][0]['lastActive'], access='input'),
             'tied lastActive values'),
        ):
            graph = copy.deepcopy(self.graph)
            mutate(graph)
            with self.assertRaisesRegex(ValueError, reason):
                verify(graph)
        for mutate in (lambda g: g['sessions'][0]['windows'][0]['panes'].pop(),
                       lambda g: g['presentations'][0].update(session='missing'),
                       lambda g: g['sessions'][0]['windows'][0]['layout'].update(value='0000,80x24,0,0,0'),
                       lambda g: g['presentations'].append(dict(g['presentations'][0])),
                       lambda g: g['presentations'][0].pop('lastActive'),
                       lambda g: g['sessions'][0]['windows'][0]['panes'][1].update(id='p0'),
                       lambda g: g['sessions'][0].update(sizePolicy='fixed', fixedSize={'cols': 80, 'rows': 24},
                                                         sizeOwner='v.wall')):
            graph = copy.deepcopy(self.graph)
            mutate(graph)
            with self.assertRaises((ValueError, ValidationError)):
                verify(graph)

    def test_native_replacement_refuses_unknown(self):
        self.assertEqual(tmux_replacement((FIXTURES / 'tmux.conf').read_bytes()),
                         {'scrollbackLines': 10000, 'sizePolicy': 'smallest', 'term': 'tmux-256color'})
        for text in (b'set -g -q', b'set -g history-limit 1_000',
                     'set -g history-limit 100\u2028set -g history-limit 200'.encode()):
            with self.assertRaisesRegex(Unsupported, 'line 1:'):
                tmux_replacement(text)
        with self.assertRaisesRegex(Unsupported, 'line 1:'):
            ssh_replacement('Host a\u2028HostName evil.example'.encode())
        self.assertEqual(ssh_replacement(b'Host a\r\nHostName x.example\v\r\n'),
                         {'a': {'hostname': 'x.example\v'}})
        cases = ((tmux_replacement, 'tmux.conf', 'future-required-hook'),
                 (alacritty_replacement, 'alacritty.toml', 'future-required-shader'),
                 (ssh_replacement, 'ssh_config', 'Future-Required-Option'))
        for parse, name, token in cases:
            with self.subTest(name=name), self.assertRaisesRegex(Unsupported, token):
                parse((FIXTURES / 'reject' / name).read_bytes())
        with self.assertRaises(Unsupported):
            ssh_replacement(b'Host *\n  User root\n')

    def test_tmux_layout_depth_is_bounded(self):
        body = '1x1,0,0{' * 128 + '1x1,0,0,1' + '}' * 128
        with self.assertRaisesRegex(ValueError, 'nesting exceeds supported depth'):
            tmux_layout_leaves(f'{tmux_checksum(body)},{body}')

    @unittest.skipUnless(shutil.which('tmux'), 'tmux not installed')
    def test_live_tmux_layout_adopts(self):
        socket = f'ozma-sdk-{id(self)}'
        def tmux(*args):
            return subprocess.run(['tmux', '-L', socket, '-f', '/dev/null', *args],
                                  capture_output=True, text=True, check=True).stdout.strip()
        try:
            tmux('new-session', '-d', '-x', '80', '-y', '24', '-s', 'adopt')
            tmux('split-window', '-h', '-t', 'adopt')
            tmux('split-window', '-v', '-t', 'adopt')
            layout = tmux('list-windows', '-t', 'adopt', '-F', '#{window_layout}')
        finally:
            subprocess.run(['tmux', '-L', socket, 'kill-server'], capture_output=True)
        self.assertEqual(tmux_layout_panes(layout), 3)
        graph = copy.deepcopy(self.graph)
        window = graph['sessions'][0]['windows'][0]
        window['layout']['value'] = layout
        window['panes'].append({'id': 'p2', 'endpoint': 'db1.shell'})
        verify(graph)


class Clipboard(unittest.TestCase):
    def setUp(self):
        self.graph = verify(json.loads((FIXTURES / 'terminal-graph.json').read_text()))
        self.copy = {'clipboard': 'write', 'selection': 'c', 'data': 'aGk='}

    def test_copy_without_permission_is_removed(self):
        rendered, requests = filter_program_output(b'\x1b]52;c;aGk=\x07')
        self.assertEqual((rendered, requests), (b'', []))

    def test_default_follows_active_presentation(self):
        _, (request,) = filter_program_output(b'\x1b]52;c;aGk=\x07', {'clipboard-write'})
        self.assertEqual(request, self.copy)
        # v.laptop has the greatest lastActive among input presentations.
        self.assertEqual(route_clipboard(self.graph, 'db1.main', request),
                         {'status': 'routed', 'operation': 'write', 'targets': ['cb.laptop']})
        self.graph['presentations'][2]['lastActive'] = 99
        self.assertEqual(route_clipboard(self.graph, 'db1.main', request)['targets'], ['cb.phone'])

    def test_observers_do_not_receive_the_copy(self):
        self.graph['presentations'][3].update(lastActive=1000, clipboard='cb.web')
        self.assertEqual(route_clipboard(self.graph, 'db1.main', self.copy)['targets'], ['cb.laptop'])

    def test_explicit_links_go_anywhere(self):
        self.graph['sessions'][0]['clipboard'] = {'mode': 'linked', 'links': [
            {'clipboard': 'cb.db1', 'direction': 'both'}, {'clipboard': 'cb.web', 'direction': 'write'}]}
        verify(self.graph)
        self.assertEqual(route_clipboard(self.graph, 'db1.main', self.copy)['targets'], ['cb.db1', 'cb.web'])
        self.assertEqual(route_clipboard(self.graph, 'db1.main', dict(self.copy, clipboard='read'))['targets'],
                         ['cb.db1'])

    def test_no_clipboard_refuses(self):
        for view in self.graph['presentations']:
            view.pop('clipboard', None)
        self.assertEqual(route_clipboard(self.graph, 'db1.main', self.copy)['status'], 'refused')

    def test_paste_query_needs_read_permission(self):
        query = b'\x1b]52;c;?\x07'
        self.assertEqual(filter_program_output(query, {'clipboard-write'})[1], [])
        self.assertEqual(filter_program_output(query, {'clipboard-read'})[1][0]['clipboard'], 'read')

    def test_links_must_resolve(self):
        self.graph['sessions'][0]['clipboard'] = {'mode': 'linked', 'links': [{'clipboard': 'nowhere', 'direction': 'write'}]}
        with self.assertRaisesRegex(ValueError, 'links no clipboard'):
            verify(self.graph)
        self.graph['sessions'][0]['clipboard'] = {'mode': 'follow-active', 'links': [{'clipboard': 'cb.web', 'direction': 'write'}]}
        with self.assertRaises(ValidationError):
            verify(self.graph)


class Credentials(unittest.TestCase):
    def setUp(self):
        self.graph = verify(json.loads((FIXTURES / 'terminal-graph.json').read_text()))

    def test_plan_uses_only_admitted_references(self):
        plan = credential_plan(self.graph, 't.ssh', {'c.ozma-cert', 'c.deploy-key', 'c.prod-hosts'})
        self.assertEqual(plan, {'status': 'planned', 'hostTrust': 'c.prod-hosts', 'withheld': [],
                                'try': [{'credential': 'c.ozma-cert', 'release': 'sign-only'},
                                        {'credential': 'c.deploy-key', 'release': 'sign-only'}]})
        # The Ozma-issued certificate alone is enough; the vault key is reported withheld.
        plan = credential_plan(self.graph, 't.ssh', {'c.ozma-cert', 'c.prod-hosts'})
        self.assertEqual([c['credential'] for c in plan['try']], ['c.ozma-cert'])
        self.assertEqual(plan['withheld'], ['c.deploy-key'])

    def test_refuses_without_host_trust_or_credential(self):
        self.assertEqual(credential_plan(self.graph, 't.ssh', {'c.ozma-cert'})['reason'], 'host trust unavailable')
        self.assertEqual(credential_plan(self.graph, 't.ssh', {'c.prod-hosts'})['reason'], 'no usable credential')
        transport = next(t for t in self.graph['transports'] if t['id'] == 't.ssh')
        del transport['auth']['hostTrust']
        for provider in ('openssh', 'mosh'):
            transport['provider'] = provider
            with self.subTest(provider=provider):
                plan = credential_plan(self.graph, 't.ssh', {'c.ozma-cert'})
                self.assertEqual((plan['status'], plan['reason']), ('refused', 'host trust unavailable'))

    def test_graph_holds_references_not_material(self):
        bad = copy.deepcopy(self.graph)
        bad['credentials'][1]['privateKey'] = '-----BEGIN OPENSSH PRIVATE KEY-----'
        with self.assertRaises(ValidationError):
            verify(bad)

    def test_credential_rules(self):
        cases = [
            ('Ozma sessions are issued by Ozma', 0, {'kind': 'ozma-session', 'source': {'type': 'vault', 'vault': 'v', 'item': 'i'}}),
            ('a password cannot be used sign-only', 1, {'kind': 'password'}),
            ('only host trust is public material', 1, {'release': 'public'}),
            ('agent location is not in the graph', 1, {'source': {'type': 'agent', 'location': 'nowhere'}}),
        ]
        for name, index, change in cases:
            with self.subTest(name):
                bad = copy.deepcopy(self.graph)
                bad['credentials'][index].update(change)
                with self.assertRaisesRegex(ValueError, name):
                    verify(bad)
        bad = copy.deepcopy(self.graph)
        bad['transports'][0]['auth']['credentials'].append('c.prod-hosts')
        with self.assertRaisesRegex(ValueError, 'is not a client credential'):
            verify(bad)
        agent = copy.deepcopy(self.graph)
        agent['credentials'][1]['source'] = {'type': 'agent', 'location': 'v.laptop'}
        verify(agent)
