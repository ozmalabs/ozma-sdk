# SPDX-License-Identifier: MIT
import unittest

from ozma_sdk.ozmafs import PinnedFile
from ozma_sdk.resource_access import FilesAdapter, RecordAdapter, Resolver


class FakeRecords:
    def read(self, record):
        return {'id': record, 'version': 4}

    def update(self, record, version, state, attempt, **kwargs):
        if version != 4:
            raise ValueError('stale')
        return {'id': record, 'state': state, 'attempt': attempt}


class ResourceAccessTests(unittest.TestCase):
    def test_reauthorization_capabilities_and_conditional_proposals(self):
        calls = []
        allowed = True

        def authorize(actor, identity, operation):
            calls.append((actor, identity, operation))
            return allowed

        resolver = Resolver(authorize=authorize).register('record', RecordAdapter(FakeRecords()))
        resource = resolver.resolve('record:account/7', 'alice')
        self.assertEqual(resource.capabilities(), ('read', 'observe', 'propose'))
        self.assertEqual(resource.read()['version'], 4)
        self.assertEqual(resource.propose(4, {'balance': 5}, 'try-1')['state'], {'balance': 5})
        self.assertEqual([c[2] for c in calls], ['resolve', 'capabilities', 'read', 'propose'])
        allowed = False
        with self.assertRaises(PermissionError):
            resource.read()

    def test_pinned_file_reads_are_exact_and_bounded(self):
        adapter = FilesAdapter({'notes/a': PinnedFile.from_bytes('rev-9', b'abcdef')})
        resource = Resolver(authorize=lambda *_: True).register('fs', adapter).resolve('fs:notes/a', 'reader')
        self.assertEqual(resource.observe(), {'point': 'rev-9', 'size': 6})
        self.assertEqual(resource.read(2, 3), b'cde')
        self.assertEqual(resource.read(4, 99), b'ef')
        self.assertEqual(resource.read(6, 2), b'')

    def test_external_provider_and_unsupported_proposal(self):
        class External:
            def capabilities(self, name):
                return ('read',)

            def read(self, name):
                return name.upper()

        resource = Resolver(authorize=lambda *_: True).register('ext', External()).resolve('ext:item', None)
        self.assertEqual(resource.read(), 'ITEM')
        with self.assertRaises(NotImplementedError):
            resource.propose('x')


if __name__ == '__main__':
    unittest.main()
