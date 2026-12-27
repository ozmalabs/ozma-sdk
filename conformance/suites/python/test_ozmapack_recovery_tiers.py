# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace
from itertools import combinations
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_recovery_tiers import Component, Copy, Owner, Selection, assess_tiers


def replicas(name, *slots):
    return Component(name, tuple(Copy(name+str(i), tuple(ds), 'supported')
                                 for i,ds in enumerate(slots)))


class Tiers(unittest.TestCase):
    def setUp(self):
        old = Pin('a'*64, 'frame', 'native', 'b'*64)
        new = replace(old, generation='c'*64, revision='d'*64)
        self.q = Selection('fixture', new.generation, 'approved', 'epoch', 10, 20,
            replicas('trust','LX','M','RX'), replicas('catalog','LX','MX','R'),
            (replicas('body','L','MX','RX'), replicas('tail','H')),
            (Owner('preview',old,('body','tail'),1,(('L',),)),
             Owner('current',new,('body',),1,(('R',),)),
             Owner('archive',old,('body','tail'),2,(('M','L'),))))

    def check(self, q=None, now=10):
        expected = q or self.q
        stages = []
        def approve(stage, selection, time):
            stages.append(stage)
            return selection == expected and time == now
        report = assess_tiers(expected, now=now, confirm=approve)
        self.assertEqual(report.authority,'none')
        if report.outcome == 'complete':
            self.assertEqual(stages,['start','release'])
        else:
            self.assertEqual(report.cases,())
        return report

    def test_cross_tier_cut_sets(self):
        rows = {r.losses:r for r in self.check().cases}
        self.assertEqual(len(rows),16)
        for domain, tier in zip('LMR',('body','trust','catalog')):
            self.assertEqual(rows[domain,'X'].gaps,((tier,'unavailable'),))
        self.assertEqual(rows['L','M'].history,'supported')
        self.assertEqual(rows['L','M'].named_owners,(2,))
        self.assertEqual(rows['H',].pins,('unavailable','supported','unavailable'))
        self.assertEqual(rows['H',].history,'unavailable')

    def test_exact_names_beyond_depth(self):
        first = replace(self.q.owners[0], named=(('R','M','L'),('L','M','R')))
        q = replace(self.q,owners=(first,)+self.q.owners[1:])
        row = self.check(q).cases[-1]
        self.assertEqual((row.losses,row.depth_owners,row.named_owners),(('L','M','R'),(),(0,)))
        self.assertEqual(len(row.gaps),3)

    def test_route_states_and_precedence(self):
        for state in ('denied','incomplete','unavailable'):
            broken = Component('body',(Copy('slot',('X',),state),))
            q = replace(self.q,payload=(broken,self.q.payload[1]))
            self.assertEqual(self.check(q).cases[0].history,state)
            routes = replace(broken,copies=broken.copies+(Copy('other',('L',),'supported'),))
            self.assertEqual(self.check(replace(q,payload=(routes,self.q.payload[1]))).cases[0].history,'supported')

    def test_missing_evidence_and_unknown_label(self):
        first = self.q.owners[0]
        for q in (replace(self.q,approval=''),replace(self.q,catalog=None),
                  replace(self.q,owners=()),replace(self.q,payload=self.q.payload[:1]),
                  replace(self.q,owners=(replace(first,named=(('unknown',),)),)),
                  replace(self.q,manifest=Component('m',(Copy('a',None,'supported'),)))):
            self.assertEqual(self.check(q).outcome,'incomplete')

    def test_time_and_full_roster(self):
        for now in (9,20):
            self.assertEqual(self.check(now=now).outcome,'incomplete')
        self.assertEqual(self.check(now=19).outcome,'complete')
        for changed in (replace(self.q,owners=self.q.owners[:-1]),replace(self.q,epoch='other'),
                        replace(self.q,manifest=replicas('trust','L','M','R'))):
            with self.assertRaises(PermissionError):
                assess_tiers(changed,now=10,confirm=lambda s,q,t:q==self.q and t==10)

    def test_late_refusal_and_literal_callback(self):
        for callback in (lambda s,q,t:s!='release', lambda *_:1):
            with self.assertRaises(PermissionError):
                assess_tiers(self.q,now=10,confirm=callback)

    def test_limits_and_duplicate_claims(self):
        first = self.q.owners[0]
        for q in (replace(self.q,catalog=self.q.manifest),replace(self.q,owners=(first,first)),
                  replace(self.q,owners=(first,replace(first,source='other',payload=('tail',)))),
                  replace(self.q,owners=(replace(first,depth=True),)),
                  replace(self.q,manifest=replicas('many',*['L']*9)),
                  replace(self.q,manifest=replicas('many','12345678','9abcdefg'))):
            with self.assertRaises(ValueError):self.check(q)

    def test_scenario_bound(self):
        first = replace(self.q.owners[0],depth=3)
        q = replace(self.q,owners=(first,),manifest=replicas('trust','12345678','9'))
        self.assertEqual(len(self.check(q).cases),470)  # 14 domains, depth 3
        extras = tuple(combinations('123456789',4))
        def roster(n):
            return tuple(replace(first,source=str(i),named=extras[i:min(i+16,n)])
                         for i in range(0,n,16))
        self.assertEqual(len(self.check(replace(q,owners=roster(42))).cases),512)
        with self.assertRaisesRegex(ValueError,'scenario bound'):
            self.check(replace(q,owners=roster(43)))
        with self.assertRaisesRegex(ValueError,'scenario bound'):
            self.check(replace(q,manifest=replicas('trust','12345678','90')))

    def test_complete_vs_missing_and_denied(self):
        for state in ('incomplete','denied','unavailable'):
            trust = replace(self.q.manifest,copies=tuple(replace(c,state=state) for c in self.q.manifest.copies))
            r = self.check(replace(self.q,manifest=trust))
            self.assertEqual(r.outcome,'complete')
            self.assertEqual(r.cases[0].pins,(state,)*3)
        self.assertEqual(self.check(replace(self.q,manifest=None)).cases,())

    def test_digest_syntax_before_confirmation(self):
        owner = self.q.owners[0]
        for value in ('x', 'f'*65, 'A'*64, 'z'*64, '１'*64):
            for field in ('head', 'generation', 'revision'):
                q = replace(self.q, head=value) if field == 'head' else replace(
                    self.q, owners=(replace(owner, pin=replace(owner.pin, **{field: value})),))
                with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, 'digest'):
                    assess_tiers(q, now=10, confirm=lambda *_: self.fail('unexpected confirmation'))

    def test_binding_scope_and_named_attribution(self):
        first, current, archive = self.q.owners
        changed = replace(archive.pin, revision='e'*64)
        with self.assertRaisesRegex(ValueError, 'conflicting revisions'):
            self.check(replace(self.q, owners=(first, current, replace(archive, pin=changed))))
        for field in ('resource', 'representation'):
            other = replace(archive, pin=replace(changed, **{field: 'other'}))
            self.assertEqual(self.check(replace(self.q, owners=(first, other))).outcome, 'complete')
        first = replace(first, named=(('L','M'), ('M','L'), ('L','M')))
        rows = self.check(replace(self.q, owners=(first, current, archive))).cases
        self.assertEqual([r.named_owners for r in rows if r.losses == ('L','M')], [(0, 2)])
        self.assertEqual(next(r.depth_owners for r in rows if r.losses == ('L','M')), (2,))
