# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.ozmapack import Package, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_plan_scrub import scrub_plans
from ozma_sdk.ozmapack_readback import PieceReadback
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup


class RepackedHistory(unittest.TestCase):
    def test_reopen_and_scrub_old_and_new_bindings(self):
        with TemporaryDirectory() as tmp:
            src, same, changed, compact = (Path(tmp)/s for s in ('src','same','changed','compact'))
            pins, originals = [], {}
            with Package.create(src, package_id='test', alignment=4096) as p:
                for raw in (b'old', b'new'):
                    with p.workspace(expected=p.head) as w:
                        w.put('x',raw)
                    pins.append(Pin(p.head,'x','native',p.resolve('x').revision))
                    originals[_leaf(raw)] = raw
                p.snapshot(same)
                p.snapshot(changed,alignment=65536)
                p.standalone(compact)
            entries = ((_leaf(b'old'),LeafPlan(3,groups=(XorGroup('g',('a','b','p')),))),
                       (_leaf(b'new'),LeafPlan(3,('copy',))))
            staged = {loc:PieceReadback(k,loc,'try-'+loc,data) for k,plan in entries
                      for loc,data in prepare_leaf(k,originals[k],plan=plan).items()}
            # The catalog copies agree, but the historical target changes after export.
            parity = staged['p']
            for path, damaged in ((src,False),(same,False),(changed,False),(compact,False),(changed,True)):
                staged['p'] = replace(parity, data=b'xx') if damaged else parity
                with self.subTest(path=path, damaged=damaged), Package.open(path) as p:
                    view = scrub_plans(p,'test',pins,entries,scope='s',
                        stages={loc:r.stage for loc,r in staged.items()}, authorize=originals.__contains__,
                        original=lambda k,n: originals[k], authorize_target=lambda k,l,s: staged[l].key == k,
                        readback=lambda loc,n: staged[loc], max_reads=6,max_bytes=15)
                    self.assertEqual(view.all_matched, not damaged)
                    self.assertEqual(view.unconfirmed, ('p',) if damaged else ())
                    self.assertEqual(view.coverage.leaves[_leaf(b'old')].references,(0,))
                    self.assertEqual(view.target_reads,4)
