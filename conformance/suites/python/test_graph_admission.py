# SPDX-License-Identifier: MIT
import base64
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

from ozma_sdk import ozmads_code_graph as graph
from ozma_sdk.graph_admission import code_gate
from ozma_sdk.ozma_s3 import server
from ozma_sdk.ozmads_objects import Approval, Contract, ObjectError, Objects


class Admission(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'db'

    def test_atomic_and_unavailable(self):
        def paired(candidate):
            return 'a' in candidate and candidate.get('a') == candidate.get('b')

        store = Objects(self.path, validators={'paired-v1': paired})
        store.create('paired', rule='paired-v1')
        with self.assertRaisesRegex(ObjectError, 'ValidationFailed'):
            store.put('paired', 'a', b'left')
        generation = store.put_batch('paired', {k: (b'one', 'text/plain') for k in ('a', 'b')}, expected=0)
        with self.assertRaisesRegex(ObjectError, 'ValidationUnavailable'):
            Objects(self.path).put('paired', 'a', b'other')
        with self.assertRaisesRegex(ObjectError, 'ValidationFailed'):
            store.delete('paired', 'b')
        self.assertEqual(store.snapshot('paired').frontier, generation)

    def test_race_during_check(self):
        def approve(candidate):
            if candidate.get('slow'):
                store.put('gated', 'fast', b'new')
            return True

        store = Objects(self.path, validators={'check-v1': approve})
        store.create('gated', rule='check-v1')
        with self.assertRaisesRegex(ObjectError, 'PreconditionFailed'):
            store.put('gated', 'slow', b'old')
        self.assertEqual([r['key'] for r in store.list('gated')[0]], ['fast'])

    def test_http_rejection(self):
        store = Objects(self.path, validators={'schema-v1': lambda data: data.get('key') == b'valid'})
        store.create('gated', rule='schema-v1')
        with server(store) as http:
            thread = threading.Thread(target=http.handle_request)
            thread.start()
            try:
                with closing(HTTPConnection('127.0.0.1', http.server_port, timeout=5)) as client:
                    client.request('PUT', '/gated/key', body=b'wrong')
                    self.assertEqual(client.getresponse().status, 422)
            finally:
                thread.join(timeout=5)
        self.assertEqual(store.snapshot('gated').frontier, 0)

    @unittest.skipUnless(shutil.which('git'), 'requires git')
    def test_session_cannot_bypass_rule(self):
        from ozma_sdk.object_sessions import BucketSessions

        store = Objects(self.path, validators={'limit-v1': lambda values: values.get('limit') == b'8'})
        store.create('bounded', rule='limit-v1')
        store.put('bounded', 'limit', b'8')
        sessions = BucketSessions(store, 'bounded')
        root = self.path.parent / 'work'
        sessions.init(root)
        work = sessions.checkout(root, 'alice')
        (work / 'files/limit').write_bytes(b'9')
        with self.assertRaisesRegex(ObjectError, 'ValidationFailed'):
            sessions.candidate(root, ['alice:files'], publish=True)
        self.assertEqual(store.get('bounded', 'limit')['body'], b'8')

    def test_contract_survives_reopen_and_rejects_weaker_claims(self):
        contract = Contract('guard/1', 'model-v1', 'all states safe', ('proof',))
        store = Objects(self.path, validators={'guard/1': lambda _: True})
        store.create('strict', rule=contract)
        self.assertEqual(Objects(self.path).contract('strict'), contract)
        with self.assertRaisesRegex(ObjectError, 'BucketAlreadyExists'):
            store.create('strict', rule='guard/1')
        for answer in (
            True,
            Approval('test', 'all states safe', 'ref', 'model-v1'),
            Approval('proof', 'one state safe', 'ref', 'model-v1'),
            Approval('proof', 'all states safe', 'ref', 'model-v2'),
        ):

            def verify(_, decision=answer):
                return decision

            writer = Objects(self.path, validators={'guard/1': verify})
            with self.assertRaisesRegex(ObjectError, 'EvidenceMismatch'):
                writer.put_batch('strict', {'x': (b'body', 'text/plain')}, expected=0)
        self.assertEqual(store.snapshot('strict').frontier, 0)

    @unittest.skipUnless(shutil.which('rustc'), 'requires Rust')
    def test_rust_graph_contract(self):
        # Compile only these fixed local test inputs. Never execute uploaded code.
        def check(language, source):
            if language != 'rust':
                return False
            passed = (
                subprocess.run(
                    ['rustc', '--crate-type=lib', '--emit=metadata', '--edition=2021', '-'],
                    cwd=self.path.parent,
                    input=source + contract,
                    capture_output=True,
                    timeout=30,
                    check=False,
                ).returncode
                == 0
            )
            if passed and exhaustive:
                return Approval(
                    'exhaustive-const-evaluation',
                    'all u8 inputs: admit(n) iff n <= 8',
                    'fixture:rust-u8-contract-v1',
                    model='pure-u8-to-bool',
                )
            return passed

        exhaustive = False
        contract = b'\nconst _: () = assert!(admit(8) && !admit(9));\n'
        store = Objects(self.path, validators={'rust-boundary-v1': code_gate('program.json', check)})
        store.create('program', rule='rust-boundary-v1')
        fixture = Path(__file__).resolve().parents[2] / 'golden/code-graph-draft-1.json'

        def encode(expression):
            tree = graph.current(json.loads(fixture.read_bytes()))
            source = b'pub const fn admit(n:u8)->bool {' + expression + b'}'
            tree['nodes']['b'].update(kind='source', data=base64.b64encode(source).decode())
            return json.dumps(graph.create(tree, authority='graph')).encode()

        good = encode(b'n <= 8')
        store.put('program', 'program.json', good)
        for bad in (b'{}', encode(b'n <='), encode(b'n + 1'), encode(b'n <= 9')):
            with self.assertRaisesRegex(ObjectError, 'ValidationFailed'):
                store.put('program', 'program.json', bad)
        self.assertEqual(store.get('program', 'program.json')['body'], good)
        subtle = encode(b'n <= 8 || n == 200')
        store.put('program', 'program.json', subtle)
        exhaustive = True
        contract = b"""\nconst _: () = {
            let mut n = 0u16;
            while n < 256 { assert!(admit(n as u8) == (n <= 8)); n += 1; }
        };"""
        proof_store = Objects(self.path, validators={'rust-all-u8-v1': code_gate('program.json', check)})
        proof_store.create(
            'proved',
            rule=Contract(
                'rust-all-u8-v1',
                'pure-u8-to-bool',
                'all u8 inputs: admit(n) iff n <= 8',
                ('exhaustive-const-evaluation',),
            ),
        )
        with self.assertRaisesRegex(ObjectError, 'ValidationFailed'):
            proof_store.put('proved', 'program.json', subtle)
        seq = proof_store.put('proved', 'program.json', good)['revision']
        self.assertEqual(Objects(self.path).approval('proved', seq)['method'], 'exhaustive-const-evaluation')
