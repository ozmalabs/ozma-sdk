# SPDX-License-Identifier: MIT
import json
import tempfile
import unittest
from pathlib import Path

from ozma_sdk.ozmafs import PinnedFile
from ozma_sdk.ozmafs_sessions import Sessions, View


class Memory:
    """Test the coordinator without SQLite or domain-specific modules."""

    recipe = 'counter/1'

    def init(self, path, private_state):
        self.states = [private_state]

    def current(self, path):
        return len(self.states) - 1, self.states[-1]

    def history(self, path):
        return list(enumerate(self.states))

    def propose(self, generation, base, edited, source):
        return {'generation': generation, 'base': base, 'source': source, 'changes': edited}

    def publish(self, path, proposals, *, preview=False, expected_generation=None):
        generation, _ = self.current(path)
        state = proposals[0]['changes']
        if preview:
            return generation, state
        if expected_generation != generation:
            raise ValueError('stale generation')
        self.states.append(state)
        return self.current(path)


def export(path, state):
    path.write_text(str(state['count']))
    return {'radix': 10}


def read(path, base, meta):
    return {'count': int(path.read_text(), meta['radix'])}


def pin(point, state):
    return [('count', PinnedFile.from_bytes(point, str(state['count']).encode()))]


class SessionTests(unittest.TestCase):
    def test_ozma_delta_compatibility(self):
        from ozma_sdk import ozma_delta
        from ozma_sdk.ozmafs_store import SnapshotStore

        self.assertIs(ozma_delta.Sessions, Sessions)
        self.assertIs(ozma_delta.View, View)
        self.assertIs(ozma_delta.SnapshotStore, SnapshotStore)
        self.assertEqual(ozma_delta.change_ir.SCHEMA, 'org.ozma.change-ir/1')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'counter'
        self.view = View('count.txt', export, read, pin)
        self.app = Sessions('counter/1', Memory(), {'text': self.view})
        self.app.init(self.root, {'count': 1})

    def test_alternate_authority(self):
        work = self.app.checkout(self.root, 'a')
        (work / 'count.txt').write_text('2')
        selections = ['a:text']
        preview = self.app.candidate(self.root, iter(selections))
        self.assertEqual(preview['generation'], 0)
        result = self.app.candidate(self.root, selections, publish=True, expected=preview['candidate'])
        self.assertEqual(result['generation'], 1)
        for generation, expected in [(0, b'1'), (1, b'2')]:
            item = dict(self.app.pinned_views(self.root, generation))['count']
            self.assertEqual(item.read(0, 1), expected)
        with self.assertRaisesRegex(ValueError, 'candidate changed'):
            self.app.candidate(self.root, selections, publish=True, expected=preview['candidate'])

    def test_manifest_and_paths(self):
        work = self.app.checkout(self.root, 'a')
        path = work.parent / 'manifest.json'
        original = json.loads(path.read_bytes())
        for key, value in [
            ('recipe', 'other/1'),
            ('scope', 'foreign'),
            ('generation', False),
            ('stateSha256', ''),
            ('views', None),
        ]:
            path.write_text(json.dumps({**original, key: value}))
            with self.assertRaises(ValueError):
                self.app.collect(self.root, ['a:text'])
        for selections in [[], ['../a:text'], ['a:unknown']]:
            with self.assertRaises(ValueError):
                self.app.collect(self.root, selections)

    def test_proposal_cannot_replace_public_base(self):
        self.app.checkout(self.root, 'a')
        self.app.store.propose = lambda g, base, edited, source: {
            'generation': g,
            'base': {**base, 'serial': 'private'},
            'changes': edited,
            'source': source,
        }
        with self.assertRaisesRegex(ValueError, 'public base'):
            self.app.collect(self.root, ['a:text'])

    def test_collisions_and_export_cleanup(self):
        with self.assertRaises(ValueError):
            Sessions('counter/1', Memory(), {'a': self.view, 'b': self.view})
        with self.assertRaises(ValueError):
            Sessions('counter/1', Memory(), {'a': View('../escape', export, read)})
        other = View('other', lambda path, state: {}, read, pin)
        app = Sessions('counter/1', self.app.store, {'a': self.view, 'b': other})
        with self.assertRaises(ValueError):
            app.pinned_views(self.root)
        with self.assertRaises(ValueError):
            app.checkout(self.root, 'partial')
        self.assertFalse((self.root / 'sessions/partial').exists())
