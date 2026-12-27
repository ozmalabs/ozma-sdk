# SPDX-License-Identifier: MIT
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk import Package
from ozma_sdk.ozmapack_cache_projection import Declaration, project_cache_claims
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_protection import Binding, Observation, assess, identify
from ozma_sdk.ozmapack_requirements import Request, Requirement
from ozma_sdk.ozmapack_snapshot_readback import check_snapshot_readback


class RepackAuthority(unittest.TestCase):
    def test_replaced_storage_and_shared_cache_claims(self):
        with TemporaryDirectory() as tmp:
            src, dst = Path(tmp)/'src', Path(tmp)/'dst'
            with Package.create(src, package_id='example', alignment=4096) as p:
                with p.workspace(expected=p.head) as w:
                    old = w.put('x', b'A')
                    alias = w.put('alias', b'A')
                first = p.head
                with p.workspace(expected=first) as w:
                    new = w.put('x', b'B')
                head = p.head
                p.snapshot(dst, alignment=65536, max_file_bytes=1 << 20)

            def evidence(pack, incarnation):
                # Synthetic complete-copy observation after checking this specific file.
                block = identify(pack, 'x', at=first, expected=old)
                self.assertEqual(pack.block(block.digest), b'A')
                binding = Binding('store', incarnation, ('rack',), 'map:'+incarnation, 'fixture', 1, 10)
                row = Observation(block, 'store', incarnation, 'slot', 'durable', 'verified',
                                  'read:'+incarnation, 'fixture', 1, 10, None)
                return binding, row

            with Package.open(src) as source, Package.open(dst) as copy:
                for pack in (source, copy):
                    pack.verify(expected=head)
                check_snapshot_readback(source, copy, 'example', expected_head=head, alignment=65536,
                                        max_blocks=2, max_bytes=2, max_length=1 << 20)
                prior, original = evidence(source, 'before')
                current, fresh = evidence(copy, 'after')
                self.assertEqual(original.block, fresh.block)

                def recovery(binding, observation):
                    return assess(copy, 'x', at=first, expected=old, now=5, losses=0,
                                  bindings=(binding,), observations=(observation,))['recovery']

                # An internally consistent old roster still describes the old instance.
                self.assertEqual(recovery(prior, original), 'supported')
                self.assertEqual(recovery(current, original), 'unproven')
                self.assertEqual(recovery(current, fresh), 'supported')

                def owner(point, key, rev, name, ram):
                    pin = Pin(point, key, 'native', rev)
                    rule = Requirement(name, (), (('ram', ram), ('preview', 'allow')))
                    return Declaration(Request(pin, rule), 'pool')

                owners = (owner(first, 'x', old, 'archive', 'deny'),
                          owner(first, 'alias', alias, 'early', 'allow'),
                          owner(head, 'x', new, 'current', 'allow'),
                          owner(head, 'alias', alias, 'live', 'allow'))
                for scope, expected in [('ram', None), ('preview', 'pool')]:
                    view = project_cache_claims(copy, 'example', owners, scopes=('ram', 'preview'),
                                                scope=scope, partitions=('pool',))
                    leaf = view.leaves[fresh.block.digest]
                    self.assertEqual(leaf.references, (0, 1, 3))
                    self.assertEqual(leaf.owner, expected)
                    self.assertEqual(view.authority, 'none')
