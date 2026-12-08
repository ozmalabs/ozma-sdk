# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from directory_ir import ingest, recover, verify, projection
import base64
import hashlib


def project(kind, collection, data, **meta):
    return projection([dict(name='fixture', scope='tenant-A', kind=kind, collection=collection,
                            bytes=base64.b64encode(data).decode(), sha256=hashlib.sha256(data).hexdigest(), **meta)])


def matches_role_scope(edge, target):
    scope = edge['roleScope']
    # The pinned test evaluator understands only a directory scope in this tenant.
    return (scope.get('appScopeId') is None and target[0] == edge['from'][1]
            and scope.get('directoryScopeId') in ('/', target[1]))


class DirectoryFidelity(unittest.TestCase):
    def setUp(self):
        self.directory = ROOT / 'examples/directory'
        self.manifest = json.loads((self.directory / 'capture.json').read_text())
        self.ir = ingest(self.manifest, self.directory)

    def test_ranged_membership_is_an_explicit_residual(self):
        nodes, edges, residuals = project('ldif', 'directory', b'dn: cn=large\nmember;range=0-1499: cn=a\n')
        self.assertEqual(edges, [])
        self.assertIn('member;range=0-1499', nodes[0]['attributes'])
        self.assertEqual(residuals[0]['reason'], 'uninterpreted-attribute-options')
        self.assertEqual(residuals[0]['attribute'], 'member;range=0-1499')

    def test_exact_reconstruction_and_trust(self):
        ir = json.loads(json.dumps(self.ir))
        for source in self.manifest['documents']:
            self.assertEqual(recover(ir, source['name']), (self.directory / source['file']).read_bytes())
        trusts = [e['trust'] for e in ir['edges'] if 'trust' in e]
        self.assertEqual(trusts, [dict(localDomain='a.example', partner='b.example', direction=2, attributes=8)])
        # Outbound relative to A: A trusts B. B identities may authenticate
        # to A, subject to restrictions. No implied reciprocal path or grant.
        paths = set()
        for trust in trusts:
            if trust['direction'] & 2:
                paths.add((trust['partner'], trust['localDomain']))
            if trust['direction'] & 1:
                paths.add((trust['localDomain'], trust['partner']))
        def allowed(identity_domain, resource_domain, resource_grant):
            return (identity_domain, resource_domain) in paths and resource_grant
        self.assertTrue(allowed('b.example', 'a.example', True))
        self.assertFalse(allowed('a.example', 'b.example', True))
        self.assertFalse(allowed('b.example', 'a.example', False))
        self.assertEqual(ir['gaps'], self.manifest['gaps'])

    def test_tampered_projection_rejected(self):
        self.ir['edges'][-1]['trust']['direction'] = 3
        with self.assertRaisesRegex(ValueError, 'projection differs'):
            verify(self.ir)

    def test_bad_capture_is_rejected_before_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = next(source for source in self.manifest['documents'] if source['kind'] == 'graph')
            (root / source['file']).write_text('{"value":null}')
            with self.assertRaisesRegex(ValueError, "invalid directory capture: .*snapshot"):
                ingest({'documents': [source]}, root)

    def test_rejects_ambiguous_ldif_and_invalid_graph_operands(self):
        with self.assertRaisesRegex(ValueError, 'exactly one DN'):
            project('ldif', 'entries', b'dn: cn=a\ndn: cn=b\n')
        with self.assertRaisesRegex(ValueError, 'one direction and one attribute'):
            project('ldif', 'entries', b'dn: cn=a\nobjectClass: trustedDomain\ntrustPartner: b\n'
                    b'trustDirection: 1\ntrustDirection: 2\ntrustAttributes: 0\n', owner='a')
        with self.assertRaisesRegex(ValueError, 'JSON collection page'):
            project('graph', 'members', b'{"value":null}', owner='team')
        with self.assertRaisesRegex(ValueError, 'identity or relationship operand'):
            project('graph', 'roleAssignments', b'{"value":[{"id":"r","principalId":false}]}')

    def test_ldif_does_not_split_lone_carriage_return(self):
        nodes, _, _ = project('ldif', 'entries', b'dn: cn=a\nphoto: first\rsecond\n')
        self.assertEqual(nodes[0]['attributes']['photo'],
                         [base64.b64encode(b'first\rsecond').decode('ascii')])

    def test_direct_and_inherited_keep_different_configuration(self):
        # Pinned test policy only: one tenant-wide reader role, one direct group.
        def admitted(ir, principal):
            groups = {e['from'][2] for e in ir['edges'] if e['relation'] == 'direct-member'
                      and e['to'] == ['graph', 'tenant-A', principal]}
            return any(e['relation'] == 'assigned-role' and e['from'][2] in groups | {principal}
                       and matches_role_scope(e, ('tenant-A', '/administrativeUnits/example'))
                       and e['to'] == ['graph', 'tenant-A', 'reader'] for e in ir['edges'])

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for source in self.manifest['documents']:
                (path / source['file']).write_bytes((self.directory / source['file']).read_bytes())
            assignment = json.loads((path / 'roles.json').read_text())
            assignment['value'][0]['principalId'] = 'alice'
            (path / 'roles.json').write_text(json.dumps(assignment))
            direct = ingest(self.manifest, path)
        for graph in (self.ir, direct):
            self.assertTrue(admitted(graph, 'alice'))
            self.assertFalse(admitted(graph, 'bob'))
        self.assertNotEqual(recover(self.ir, 'assignments'), recover(direct, 'assignments'))

    def test_scoped_assignment(self):
        assignment = {'id':'assignment', 'principalId':'alice', 'roleDefinitionId':'reader',
                      'directoryScopeId':'/administrativeUnits/A'}
        def edges(row):
            return project('graph', 'roleAssignments', json.dumps({'value':[row]}).encode())
        edge, = edges(assignment)[1]
        self.assertTrue(matches_role_scope(edge, ('tenant-A', '/administrativeUnits/A')))
        self.assertFalse(matches_role_scope(edge, ('tenant-A', '/administrativeUnits/B')))
        self.assertFalse(matches_role_scope(edge, ('other', '/administrativeUnits/A')))
        edge, = edges(assignment | {'appScopeId':'app-only'})[1]
        self.assertFalse(matches_role_scope(edge, ('tenant-A', '/administrativeUnits/A')))
        _, assignments, residuals = edges(assignment | {'directoryScopeId':None})
        self.assertFalse(assignments)
        self.assertEqual(residuals[0]['reason'], 'missing-role-scope')

    def test_delta_and_idless_rows(self):
        for page in [{'value':[{'id':'alice','@removed':{}}]}, {'value':[], '@odata.deltaLink':'next'},
                     {'value':[{'id':'team','members@delta':[]}]}]:
            with self.assertRaisesRegex(ValueError, 'delta'):
                project('graph', 'members', json.dumps(page).encode(), owner='team')
        nodes, edges, residuals = project('graph', 'config', b'{"value":[{"name":"anonymous"}]}')
        self.assertEqual((nodes, edges), ([], []))
        self.assertEqual(residuals, [dict(document='fixture', index=0, reason='missing-source-id')])

    def test_external_ldif_values(self):
        nodes, edges, residuals = project('ldif', 'entries',
            b'dn: cn=test\nphoto: literal\nphoto:: YmluYXJ5\nphoto:< file:///example\n')
        self.assertEqual(nodes[0]['attributes']['photo'], ['bGl0ZXJhbA==', 'YmluYXJ5', {'externalUrl':'file:///example'}])
        self.assertFalse(edges)
        self.assertEqual(residuals[0]['attribute'], 'photo')
