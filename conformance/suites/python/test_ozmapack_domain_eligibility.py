# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.ozmapack import Package, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_domain_eligibility import Gate, Placement, Submission, compare_eligible
from ozma_sdk.ozmapack_protection import Binding, Fragment, Observation, identify
from ozma_sdk.ozmapack_reader import LeafPlan
from ozma_sdk.ozmapack_requirements import Request, Requirement
from ozma_sdk.ozmapack_schedule_comparison import Pass
from ozma_sdk.ozmapack_selection_switch_comparison import Evidence, Inventory, Scope, Manifest
from ozma_sdk.ozmapack_switch_comparison import Costs, Receipt, Request as Query, Run


def tag(s):
    return sha256(s.encode()).hexdigest()


class Eligibility(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(TemporaryDirectory())) / 'tiny'
        with Package.create(path, package_id='tiny') as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('a', b'abc')
            previous = Pin(p.head, 'a', 'native', rev)
            with p.workspace(expected=p.head) as w:
                w.put('other', b'1')
            current = replace(previous, generation=p.head)
        self.pack = p = self.enterContext(Package.open(path))
        owners = tuple(Request(pin, Requirement(str(i), (('L',), ('M',), ('R',)), (('ram','allow'),)))
                       for i, pin in enumerate((previous, current)))
        scope = Scope(*map(tag, 'dhpge'))
        ids = tuple(map(tag, 'abc'))
        schedule = ((tag('policy'),),)
        limits = Costs(1, 3, 1, 3, 6, 1)
        manifest = Manifest(scope, ids, schedule, Inventory(3, 0, 0, 4, 12), limits, True)
        placements, submissions = [], []
        for i, key in enumerate(ids):
            domains = (('L','bus'), ('M','bus'), ('R',)) if not i else (('L',), ('M',), ('R',))
            bs = tuple(Binding(loc, loc, d, 'bind'+loc, 'inventory', 1, 4)
                       for loc, d in zip('xyz', domains))
            plan = LeafPlan(3, tuple('xyz'))
            placements.append(Placement(key, ((_leaf(b'abc'), plan),), bs, ()))
            rows = []
            for j, owner in enumerate(owners):
                block = identify(p, 'a', at=owner.pin.generation, expected=rev)
                rows.append(tuple(Observation(block, l, l, l, 'durable', 'verified',
                                              'obs'+str(j)+l, 'fixture', 1, 4, None) for l in 'xyz'))
            trial = tag('trial'+key)
            cold = Pass(-1, 1, 3, 0, True, trial, 0)
            run = Run(0, 1, schedule[0][0], tag('handle'+key), cold, replace(cold, index=0), 1, 3, 3, 3)
            receipt = Receipt(scope.demand, key, scope.epoch, (run,))
            query = Query(scope.demand, key, scope.epoch, ((1, 3),), schedule, 3, limits)
            evidence = Evidence(scope, Inventory(3, 0, 0, 3, 9), query, (receipt,))
            submissions.append(Submission(evidence, tuple(rows)))
        self.g = Gate(manifest, p.id, p.head, owners, (2, 1), ('ram',), 2, tuple(placements))
        self.s = tuple(submissions)

    def check(self, g=None, s=None, confirm=None, schedule=None):
        g = self.g if g is None else g
        s = self.s if s is None else s
        return compare_eligible(self.pack, g, s, confirm=confirm or (lambda _, a, b: (a,b)==(g,s)),
                                confirm_schedule=schedule or (lambda _,q,r: any(
                                    (q,r)==(x.measured.request,x.measured.receipts) for x in s)))

    def test_exclusion_before_ties(self):
        r = self.check()
        self.assertEqual((r.outcome,r.authority,r.eligible), ('complete','none',self.g.manifest.selections[1:]))
        self.assertEqual((r.gaps[0].owner, r.gaps[0].count_gap), ('0', ('R','bus')))
        self.assertEqual((r.frontier,r.ties), (r.rows,(r.rows,)))

    def test_single_and_none(self):
        stale = replace(self.s[1], observations=tuple(tuple(replace(o, state='unknown') for o in row)
                                                      for row in self.s[1].observations))
        r = self.check(s=(self.s[0],stale,self.s[2]))
        self.assertEqual((len(r.rows),len(r.frontier),r.ties), (1,1,()))
        r = self.check(g=replace(self.g,now=4))
        self.assertEqual((r.outcome,r.eligible,r.rows,len(r.gaps)), ('unproven',(),(),6))

    def test_budget_infeasible(self):
        m = replace(self.g.manifest,inventory_limits=Inventory(3,0,0,3,8))
        r = self.check(g=replace(self.g,manifest=m))
        self.assertEqual((r.outcome,r.frontier,len(r.rows)), ('infeasible',(),2))
        self.assertEqual(r.rows[0].excluded_by, ('union_bytes',))

    def test_missing_even_excluded(self):
        first = self.s[0]
        for missing in (self.s[1:], (replace(first,observations=first.observations[:1]),)+self.s[1:],
                        (replace(first,measured=replace(first.measured,receipts=())),)+self.s[1:]):
            r = self.check(s=missing)
            self.assertEqual((r.outcome,r.rows,r.gaps), ('incomplete',(),()))
        p = self.g.placements[0]
        g = replace(self.g,placements=(replace(p,bindings=p.bindings[:-1]),)+self.g.placements[1:])
        self.assertEqual(self.check(g=g).outcome, 'incomplete')

    def test_wrong_target_or_plan(self):
        s = self.s[0]
        with self.assertRaises(ValueError):
            self.check(s=(replace(s,observations=s.observations[::-1]),)+self.s[1:])
        p = self.g.placements[0]
        with self.assertRaises(ValueError):
            self.check(g=replace(self.g,placements=(replace(p,staged=('x',)),)+self.g.placements[1:]))

    def test_attest_full_batch_and_release(self):
        for denied in ('start','release'):
            seen = []
            def approve(stage,g,s):
                seen.append(stage)
                return (g,s)==(self.g,self.s) and stage!=denied
            with self.assertRaises(PermissionError):
                self.check(confirm=approve)
            self.assertEqual(seen[-1],denied)
        with self.assertRaises(PermissionError):
            self.check(confirm=lambda *_:1)
        with self.assertRaises(PermissionError):
            self.check(schedule=lambda stage,*_:stage!='release')

    def test_excluded_handle_reuse(self):
        e = self.s[0].measured
        r = e.receipts[0]
        changed = replace(r.runs[0],handle=self.s[1].measured.receipts[0].runs[0].handle)
        with self.assertRaisesRegex(ValueError,'cross-selection'):
            self.check(s=(replace(self.s[0],measured=replace(e,receipts=(replace(r,runs=(changed,)),))),)+self.s[1:])

    def test_missing_domains_and_rule(self):
        p = self.g.placements[0]
        b = replace(p.bindings[0],domains=None)
        changed = replace(p,bindings=(b,)+p.bindings[1:])
        g = replace(self.g,placements=(changed,)+self.g.placements[1:])
        self.assertEqual(self.check(g=g).outcome,'incomplete')
        g = replace(self.g,owners=(replace(self.g.owners[0],requirement=None),self.g.owners[1]))
        self.assertEqual(self.check(g=g).outcome,'incomplete')

    def test_wrong_fragment_and_incarnation(self):
        first = self.s[0]
        row, other = first.observations
        for bad in (replace(row[0],fragment=Fragment('g','xor',2,3,0,tag('wrong'))),
                    replace(row[0],incarnation='replaced')):
            changed = replace(first,observations=((bad,)+row[1:],other))
            with self.assertRaisesRegex(ValueError,'wrong target'):
                self.check(s=(changed,)+self.s[1:])

    def test_limits_and_named_unknown(self):
        with self.assertRaises(ValueError):
            self.check(g=replace(self.g,depths=(4,1)))
        p = self.g.placements[1]
        bindings = p.bindings[:2]+(replace(p.bindings[2],domains=('T',)),)
        g = replace(self.g,placements=(self.g.placements[0],replace(p,bindings=bindings),self.g.placements[2]))
        result = self.check(g=g)
        self.assertEqual(result.eligible,g.manifest.selections[2:])
        self.assertEqual([(x.unknown,x.count_gap) for x in result.gaps[1:]],[(('R',),None)]*2)

    def test_duplicate_pin_original_indexes(self):
        from ozma_sdk.ozmapack_protection import assess_scenarios
        old, current = self.g.owners
        extra = replace(old, requirement=replace(old.requirement, source='extra',
                        survive=(('M','L'), ('L','M'), ('absent',))))
        old = replace(old, requirement=replace(old.requirement, survive=(('L','M'),)))
        # Two nonconsecutive equal pins; index 1 shares bytes, not the pin.
        g = replace(self.g, owners=(old,current,extra), depths=(1,1,1))
        batch = tuple(replace(s, observations=s.observations+s.observations[:1]) for s in self.s)
        report = assess_scenarios(self.pack, g.package, g.owners, scopes=g.scopes, index=2,
                                  bindings=g.placements[1].bindings,
                                  observations=batch[1].observations[2], now=g.now, losses=1)
        self.assertEqual(report['selected'], (0,2))
        self.assertEqual(report['other_references'], (1,))
        self.assertEqual([(x['simultaneous_losses'],x['requested_by']) for x in report['named']],
                         [(('L','M'),[0,2]), (('absent',),[2])])
        seen = []
        def attest(stage, gate, submissions):
            seen.append(stage)
            return gate == g and submissions == batch
        r = self.check(g,batch,confirm=attest)
        self.assertEqual(seen,['start','release'])
        self.assertEqual((r.outcome,r.authority,r.rows), ('unproven','none',()))
        self.assertEqual([(x.selection,x.owner,x.named,x.unknown) for x in r.gaps],
                         [(key,'extra',(('absent',),),('absent',)) for key in g.manifest.selections])

    def test_unmet_known_clause_and_independent_depth(self):
        old, current = self.g.owners
        extra = replace(old,requirement=replace(old.requirement,source='strict',
                        survive=(('R','bus'),)))
        g = replace(self.g,owners=(old,current,extra),depths=(2,1,1))
        batch = tuple(replace(s,observations=s.observations+s.observations[:1]) for s in self.s)
        r = self.check(g,batch)
        self.assertEqual([(x.owner,x.count_gap,x.named,x.unknown) for x in r.gaps[:2]],
                         [('0',('R','bus'),(),()), ('strict',None,(('R','bus'),),())])
        self.assertEqual([x.owner for x in r.gaps[2:]], ['strict','strict'])

    def test_repeated_source_across_pins(self):
        old, current = self.g.owners
        self.assertNotEqual(old.pin,current.pin)
        duplicate = replace(current,requirement=old.requirement)
        with self.assertRaisesRegex(ValueError,'ambiguous declaration ID'):
            self.check(g=replace(self.g,owners=(old,duplicate)))

    def test_shared_slot_conflict(self):
        for i in (0,1):  # even an otherwise excluded candidate must be checked
            s = self.s[i]
            a,b = s.observations
            for change in (dict(state='unavailable'), dict(role='cache')):
                altered = replace(s,observations=(a,(replace(b[0],**change),)+b[1:]))
                with self.assertRaisesRegex(ValueError,'conflicting physical'):
                    self.check(s=self.s[:i]+(altered,)+self.s[i+1:])
        # Distinct source labels, evidence IDs and timestamps need not agree.
        altered = replace(s,observations=(a,(replace(b[0],observed=2,source='other'),)+b[1:]))
        self.assertEqual(self.check(s=(self.s[0],altered,self.s[2])),self.check())

    def test_expired_evidence_does_not_inherit(self):
        s = self.s[1]
        a,b = s.observations
        expired = tuple(replace(o,expires=2,state='unavailable') for o in b)
        changed = replace(s,observations=(a,expired))
        r = self.check(s=(self.s[0],changed,self.s[2]))
        self.assertEqual([(x.owner,x.count_gap) for x in r.gaps if x.selection==self.g.manifest.selections[1]],
                         [('1',())])

    def test_unrequested_clause_cannot_exclude(self):
        old, current = self.g.owners
        extra = replace(old,requirement=replace(old.requirement,source='extra',survive=(('R',),)))
        old = replace(old,requirement=replace(old.requirement,survive=(('L',),)))
        g = replace(self.g,owners=(old,current,extra),depths=(1,1,1))
        batch = []
        for s in self.s:
            a,b = s.observations
            # Owner 0 can prove L without z. Only owner 2 needs R on this pin.
            partial = a[:2]+(replace(a[2],state='unknown'),)
            batch.append(replace(s,observations=(partial,b,a)))
        r = self.check(g,tuple(batch))
        self.assertEqual(r.eligible,g.manifest.selections[1:])
        self.assertEqual([(x.owner,x.count_gap,x.named,x.unknown) for x in r.gaps],
                         [('0',('bus',),(),())])
        strict = replace(old,requirement=replace(old.requirement,survive=(('R',),)))
        r = self.check(replace(g,owners=(strict,current,extra)),tuple(batch))
        self.assertEqual(r.outcome,'unproven')
        self.assertTrue(all(x.owner=='0' and x.unknown==('R',) for x in r.gaps))

    def test_historical_empty_replica_slots(self):
        path = Path(self.enterContext(TemporaryDirectory())) / 'empty'
        with Package.create(path,package_id='tiny') as p:
            with p.workspace(expected=p.head) as w:
                old = w.put('a',b'')
            past = Pin(p.head,'a','native',old)
            with p.workspace(expected=p.head) as w:
                new = w.put('a',b'abc')
            current = Pin(p.head,'a','native',new)
        self.pack = self.enterContext(Package.open(path))
        owners = tuple(replace(r,pin=pt) for r,pt in zip(self.g.owners,(past,current)))
        empty = identify(self.pack,'a',at=past.generation,expected=old)
        live = identify(self.pack,'a',at=current.generation,expected=new)
        places, submissions = [], []
        for p,s in zip(self.g.placements,self.s):
            locs = ('e0','e1','e2')
            binds = tuple(Binding(l,l,(d,),'bind'+l,'inventory',1,4) for l,d in zip(locs,'LMR'))
            places.append(replace(p,entries=p.entries+((_leaf(b''),LeafPlan(0,locs)),),
                                  bindings=p.bindings+binds,staged=locs))
            historical = tuple(Observation(empty,l,l,l,'durable','verified','obs'+l,
                                           'fixture',1,4,None) for l in locs)
            present = tuple(replace(o,block=live) for o in s.observations[1])
            submissions.append(Submission(replace(s.measured,inventory=Inventory(3,3,0,6,9)),
                                          (historical,present)))
        m = replace(self.g.manifest,inventory_limits=Inventory(3,3,0,6,9))
        g = replace(self.g,manifest=m,head=self.pack.head,owners=owners,placements=tuple(places))
        result = self.check(g,tuple(submissions))
        self.assertEqual((result.eligible,result.authority),(m.selections,'none'))
        hist,live = submissions[0].observations
        submissions[0] = replace(submissions[0],observations=(hist[:-1],live))
        self.assertEqual(self.check(g,tuple(submissions)).outcome,'incomplete')
        hist = (replace(hist[0],state='unavailable'),)+hist[1:]
        submissions[0] = replace(submissions[0],observations=(hist,live))
        result = self.check(g,tuple(submissions))
        self.assertEqual([(x.owner,x.count_gap) for x in result.gaps],[('0',('M','R'))])
        short = replace(m,inventory_limits=replace(m.inventory_limits,staged_slots=2))
        result = self.check(replace(g,manifest=short),tuple(submissions))
        self.assertEqual(result.outcome,'infeasible')
        self.assertTrue(all(r.excluded_by==('staged_slots',) for r in result.rows))

    def scoped(self, g=None, s=None, cache=None, confirm=None, schedule=None):
        from ozma_sdk.ozmapack_cache_projection import Declaration
        from ozma_sdk.ozmapack_domain_eligibility import CacheScope, compare_scoped
        g = self.g if g is None else g
        s = self.s if s is None else s
        if cache is None:
            cache = CacheScope('ram', ('pool',),
                               tuple(Declaration(owner, 'pool') for owner in g.owners))
        return compare_scoped(self.pack, g, s, cache,
                              confirm=confirm or (lambda _, a, b, c: (a, b, c) == (g, s, cache)),
                              confirm_schedule=schedule or (lambda _, q, r: any(
                                  (q, r) == (x.measured.request, x.measured.receipts) for x in s)))

    def test_scoped_cache_unanimous_pool_and_separate_eligibility(self):
        r = self.scoped()
        self.assertEqual(r.authority, 'none')
        self.assertEqual(r.eligibility, self.check())
        self.assertIsNotNone(r.cache)
        self.assertEqual(r.cache.leaves[_leaf(b'abc')].owner, 'pool')

    def test_scoped_cache_first_owner_deny_withholds_leaf(self):
        old, current = self.g.owners
        denied = replace(old, requirement=replace(old.requirement, cache=(('ram', 'deny'),)))
        g = replace(self.g, owners=(denied, current))
        self.assertEqual(g.owners[1].requirement.cache, (('ram', 'allow'),))
        r = self.scoped(g=g)
        self.assertEqual(r.eligibility, self.check(g=g))
        self.assertEqual(r.authority, 'none')
        self.assertIsNotNone(r.cache)
        self.assertIsNone(r.cache.leaves[_leaf(b'abc')].owner)

    def test_scoped_cache_reversed_declarations_refused(self):
        from ozma_sdk.ozmapack_cache_projection import Declaration
        from ozma_sdk.ozmapack_domain_eligibility import CacheScope
        declarations = tuple(Declaration(owner, 'pool') for owner in self.g.owners)
        cache = CacheScope('ram', ('pool',), declarations)
        for bad in (replace(cache, declarations=declarations[::-1]),
                    replace(cache, declarations=declarations[1:]), replace(cache, scope='other')):
            with self.assertRaises(ValueError):
                self.scoped(cache=bad)

    def test_cache_permission_cannot_supply_durable_survival(self):
        cached = tuple(replace(sub, observations=tuple(
            tuple(replace(obs, role='cache') for obs in row) for row in sub.observations))
            for sub in self.s)
        result = self.scoped(s=cached)
        self.assertEqual(result.cache.leaves[_leaf(b'abc')].owner, 'pool')
        self.assertEqual((result.eligibility.outcome, result.eligibility.eligible), ('unproven', ()))

    def test_scoped_rejects_previous_storage_incarnation(self):
        first = self.g.placements[0]
        renewed = replace(first.bindings[0], incarnation='replacement')
        changed = replace(first, bindings=(renewed, *first.bindings[1:]))
        with self.assertRaisesRegex(ValueError, 'wrong target'):
            self.scoped(g=replace(self.g, placements=(changed, *self.g.placements[1:])))

    def test_scoped_cache_release_denial(self):
        seen = []
        def deny_release(stage, gate, submissions, cache):
            seen.append(stage)
            return True if stage == 'start' else 1
        with self.assertRaises(PermissionError):
            self.scoped(confirm=deny_release)
        self.assertEqual(seen[-1], 'release')

    def test_scoped_cache_incomplete_withholds_cache(self):
        r = self.scoped(s=self.s[1:])
        self.assertEqual(r.authority, 'none')
        self.assertEqual(r.eligibility, self.check(s=self.s[1:]))
        self.assertEqual(r.eligibility.outcome, 'incomplete')
        self.assertIsNone(r.cache)

    def test_scoped_cache_conflicting_partitions(self):
        from ozma_sdk.ozmapack_cache_projection import Declaration
        from ozma_sdk.ozmapack_domain_eligibility import CacheScope
        cache = CacheScope('ram', ('archive', 'live'),
                           (Declaration(self.g.owners[0], 'archive'),
                            Declaration(self.g.owners[1], 'live')))
        r = self.scoped(cache=cache)
        leaf = r.cache.leaves[_leaf(b'abc')]
        self.assertIsNone(leaf.owner)
        self.assertTrue(leaf.partition_conflict)
        self.assertEqual(leaf.references, (0, 1))
        self.assertEqual(r.eligibility, self.check())

    def test_historical_depth_and_ram_permission_cross_product(self):
        from ozma_sdk.ozmapack_cache_projection import Declaration
        from ozma_sdk.ozmapack_domain_eligibility import CacheScope
        original_cache = CacheScope('ram', ('pool',),
                                    tuple(Declaration(owner, 'pool') for owner in self.g.owners))

        def stale_confirm(stage, gate, submissions, cache):
            return (gate, submissions, cache) == (self.g, self.s, original_cache)

        for depth in (1, 2):
            results = {}
            for permission in ('allow', 'deny'):
                with self.subTest(depth=depth, permission=permission):
                    old, current = self.g.owners
                    historical = replace(old, requirement=replace(
                        old.requirement, cache=(('ram', permission),)))
                    g = replace(self.g, owners=(historical, current), depths=(depth, 1))
                    r = self.scoped(g=g)
                    expected = (self.g.manifest.selections if depth == 1
                                else self.g.manifest.selections[1:])
                    self.assertEqual(r.eligibility.eligible, expected)
                    self.assertEqual(r.cache.leaves[_leaf(b'abc')].owner,
                                     'pool' if permission == 'allow' else None)
                    results[permission] = r
                    if g == self.g:
                        self.assertEqual(self.scoped(g=g, confirm=stale_confirm), r)
                    else:
                        with self.assertRaises(PermissionError):
                            self.scoped(g=g, confirm=stale_confirm)
            self.assertEqual(results['allow'].eligibility, results['deny'].eligibility)
