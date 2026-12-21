# SPDX-License-Identifier: MIT
"""Positive contract examples for the packaged controller interaction trace."""
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))


class InteractionContracts(unittest.TestCase):
    @contextmanager
    def valid(self):
        fixture = json.loads((ROOT / 'conformance/golden/application-interaction.json').read_text())
        try:
            from application_interaction import Application
            model = Application(fixture['application'], fixture['contracts'], fixture['hints'])
            yield model, fixture['trace']
        except (KeyError, ValueError) as exc:
            self.fail(f'packaged interaction rejected: {exc!r}')

    def test_registry_paths(self):
        from schema_registry import load_registry
        spec = ROOT / 'spec'
        try:
            index = load_registry(spec)
            path = spec / 'schemas/display/application-draft-1.schema.json'
            document = json.loads(path.read_text())
            self.assertEqual(index[document['$id']], path)
            self.assertEqual(index['storage-open/draft-1'], spec / 'contracts/storage-open-draft-1.json')
        except (KeyError, ValueError) as exc:
            self.fail(f'packaged registry rejected: {exc!r}')

    def test_controller_trace(self):
        with self.valid() as (model, trace):
            self.assertEqual(model.replay(trace[:7]), ({'nodes': ['desk'], 'selected': 'desk'}, {}))
            self.assertEqual(model.replay(trace), ({'nodes': ['desk'], 'selected': 'desk', 'focus': 'desk'}, {}))

    def test_inspect_command(self):
        with self.valid() as (model, trace):
            argv = ['nodes', 'inspect', '--', 'desk']
            self.assertEqual(model.from_argv(argv, '2'), trace[3])
            self.assertEqual(model.argv(trace[3]), argv)

    def test_rpc_request_result_and_denial(self):
        with self.valid() as (model, trace):
            for n, fields in [(0, dict(method='nodes.list', params={})), (1, dict(result=['desk'])),
                              (6, dict(error=dict(code=-32000, message='denied', data='Not granted')))]:
                event = trace[n]
                key = event['request_id']
                frame = dict(jsonrpc='2.0', id=key, **fields)
                self.assertEqual(model.rpc(event), frame)
                pending = {} if n == 0 else {key: event['task']}
                self.assertEqual(model.from_rpc(frame, pending), event)
