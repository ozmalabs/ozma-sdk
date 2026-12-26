# SPDX-License-Identifier: MIT
"""A retired grouped tail can require new parity even with a readable head."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.ozmapack import GROUP_LEAF, Package, _leaf
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup, leaf_reader
from ozma_sdk.ozmapack_readback import PieceReadback, check_staged_piece
from ozma_sdk.ozmapack_rebuild import prepare_missing_piece


class RetiredReplacement(unittest.TestCase):
    def test_destination_only_history_requires_new_parity(self):
        data = b'x' * GROUP_LEAF + b'odd'
        key = _leaf(b'odd')
        plan = LeafPlan(3, groups=(XorGroup('g', ('left', 'right', 'new')),))
        with TemporaryDirectory() as tmp:
            source, thin, staged = [Path(tmp) / name for name in ('original', 'thin', 'new')]
            leaves = {}
            with Package.create(source) as p:
                with p.workspace(expected=p.head) as w:
                    w.put('grouped', data, layout='grouped')
                    w.put('live', b'live')
                retained = p.head
                with p.workspace(expected=retained) as w:
                    w.retire('grouped')
                head = p.head
                p.thin(thin, publish=leaves.__setitem__)
            old = LeafPlan(3, groups=(XorGroup('g', ('left', 'right', 'old')),))
            pieces = prepare_leaf(key, leaves[key], plan=old)
            survivors = {k: pieces[k] for k in ('left', 'right')}
            opts = dict(plan=plan, location='new', authorize=lambda k: k == key,
                        fetch=lambda loc, n: survivors[loc], max_fetches=2)
            with staged.open('xb') as f:
                f.write(f'{key} new attempt\n'.encode() + prepare_missing_piece(key, **opts))

            def observe(loc, n):
                with staged.open('rb') as f:
                    return PieceReadback(*f.readline().decode().split(), f.read())

            check_staged_piece(key, **opts, stage='attempt', authorize_target=lambda *_: True, readback=observe)
            # Neither the old parity nor the second data slot is in this read view.
            destination = {k: v for k, v in leaves.items() if k != key}
            destination['left'] = survivors['left']
            plans = {k: LeafPlan(len(v), (k,)) for k, v in leaves.items() if k != key}
            plans[key] = plan

            def fetch(loc, n):
                if loc not in destination:
                    raise Unavailable()
                return destination[loc]

            reader = leaf_reader(authorize=plans.__contains__, plan=plans.__getitem__, fetch=fetch)
            with Package.open(thin, blocks=reader) as p:
                self.assertEqual(p.resolve('live').read(0, 4), b'live')
                with self.assertRaises(Unavailable):
                    p.verify(expected=head)
                destination['new'] = observe('new', 2).data
                p.verify(expected=head)
                self.assertEqual(p.resolve('grouped', at=retained).read(0, len(data)), data)
