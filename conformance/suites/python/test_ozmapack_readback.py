# SPDX-License-Identifier: MIT
"""Synthetic source and staging stores; no physical repair or publication."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk.ozmapack import CHUNK, PAGE, Package, _leaf
from ozma_sdk.ozmapack_encode import prepare_leaf
from ozma_sdk.ozmapack_reader import LeafPlan, Unavailable, XorGroup, leaf_reader
from ozma_sdk.ozmapack_rebuild import prepare_missing_piece
from ozma_sdk.ozmapack_readback import PieceReadback, check_staged_piece


def group(name):
    return XorGroup(name, (name + '/0', name + '/1', name + '/p'))


class Readback(unittest.TestCase):
    def setUp(self):
        self.key = _leaf(b'abcde')
        self.plan = LeafPlan(5, ('missing',), (group('a'), group('b')))
        self.target = 'a/p'
        self.sources = dict(prepare_leaf(self.key, b'abcde', plan=self.plan))
        del self.sources['missing']
        # Keep the selected piece in the source map to expose accidental use.
        self.staged = PieceReadback(self.key, self.target, 'attempt-2', b'\x05\x07c')
        self.calls = []
        self.live = True

    def fetch(self, loc, n):
        self.assertNotEqual(loc, self.target)
        self.calls.append(('source', loc, n))
        if loc not in self.sources:
            raise Unavailable('missing')
        return self.sources[loc]

    def observe(self, loc, n):
        self.calls.append(('target', loc, n))
        return self.staged

    def check(self, **overrides):
        self.calls.clear()
        options = dict(key=self.key, plan=self.plan, location=self.target, stage='attempt-2',
                       authorize=lambda k: k == self.key, fetch=self.fetch,
                       authorize_target=lambda k, loc, stage: self.live and (k, loc, stage) ==
                       (self.key, self.target, 'attempt-2'), readback=self.observe)
        options.update(overrides)
        return check_staged_piece(**options)

    def test_one_separate_read_and_fresh_recheck(self):
        self.assertIsNone(self.check(max_fetches=3))
        self.assertEqual(self.calls, [('source', 'missing', 5), ('source', 'a/0', 3),
                                     ('source', 'a/1', 3), ('target', 'a/p', 3)])
        self.staged = replace(self.staged, data=b'bad')
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            self.check()
        self.assertEqual(sum(c[0] == 'target' for c in self.calls), 1)
        self.sources.clear()
        with self.assertRaises(Unavailable):
            self.check()
        self.assertFalse(any(c[0] == 'target' for c in self.calls))

    def test_stale_same_bytes_wrong_location_or_key(self):
        good = self.staged
        for observed in (replace(good, stage='attempt-1'), replace(good, location='b/p'),
                         replace(good, key=_leaf(b'ABCDE')), None, good.data):
            self.staged = observed
            with self.assertRaisesRegex(ValueError, 'identity'):
                self.check()
            self.assertEqual(self.calls[-1], ('target', self.target, 3))
        for bad in (b'', good.data[:-1], good.data + b'!', b'bad', bytearray(good.data)):
            self.staged = replace(good, data=bad)
            with self.assertRaisesRegex(ValueError, 'mismatch'):
                self.check()

    def test_denials_before_and_during_reads(self):
        for name in ('authorize', 'authorize_target'):
            for denied in (False, None, 1):
                with self.assertRaises(PermissionError):
                    self.check(**{name: lambda *_: denied})
                self.assertFalse(self.calls)

        def revoke(loc, n):
            data = self.fetch(loc, n)
            if loc == 'a/1':
                self.live = False
            return data

        with self.assertRaises(PermissionError):
            self.check(fetch=revoke)
        self.assertEqual(self.calls[-1][0], 'source')
        self.live = True

        def expire(loc, n):
            self.live = False
            return self.observe(loc, n)

        with self.assertRaises(PermissionError):
            self.check(readback=expire)
        self.assertEqual(self.calls[-1][0], 'target')

    def test_interruption_and_denial_never_retry_target(self):
        for error in (PermissionError, InterruptedError, Unavailable, TimeoutError):
            def stop(loc, n):
                self.calls.append(('stop', loc, n))
                raise error('stop')

            with self.assertRaisesRegex(error, 'stop'):
                self.check(readback=stop)
            self.assertEqual(len(self.calls), 4)
            self.assertEqual(self.calls[-1], ('stop', 'a/p', 3))
            if error is not Unavailable:
                with self.assertRaisesRegex(error, 'stop'):
                    self.check(fetch=stop)
                self.assertEqual(self.calls, [('stop', 'missing', 5)])
        self.assertIsNone(self.check())

    def test_source_budget_corruption_and_group_isolation(self):
        with self.assertRaisesRegex(Unavailable, 'budget'):
            self.check(max_fetches=2)
        self.assertEqual(len(self.calls), 2)
        self.sources['a/1'] = b'bad'
        self.check(max_fetches=5)
        self.assertEqual([row[1] for row in self.calls], ['missing', 'a/0', 'a/1', 'b/0', 'b/1', 'a/p'])
        del self.sources['b/0'], self.sources['b/p']
        with self.assertRaises(Unavailable):
            self.check()
        self.assertTrue(all(row[0] == 'source' for row in self.calls))

    def test_invalid_requests_before_io(self):
        same = self.fetch
        for opts in (dict(stage=''), dict(stage='x'*257), dict(key='bad'), dict(location='other'),
                     dict(max_fetches=True), dict(max_fetches=33), dict(readback=None),
                     dict(authorize_target=None), dict(fetch=same, readback=same),
                     dict(plan=LeafPlan(5, groups=(XorGroup('a', ('a/0', None, 'a/p')),)))):
            with self.assertRaises((ValueError, TypeError)):
                self.check(**opts)
            self.assertFalse(self.calls)

    def test_empty_and_maximum_whole_copy(self):
        for n in (0, CHUNK):
            raw = bytes(n)
            key = _leaf(raw)
            plan = LeafPlan(n, ('lost', 'other'))
            seen = []

            def readback(loc, size):
                seen.append((loc, size))
                return PieceReadback(key, loc, 'one', raw)

            check_staged_piece(key, plan=plan, location='lost', stage='one', authorize=lambda _: True,
                               fetch=lambda loc, size: {'other': raw}[loc], max_fetches=1,
                               authorize_target=lambda *_: True, readback=readback)
            self.assertEqual(seen, [('lost', n)])

    def test_package_verification_can_skip_damaged_parity(self):
        raw = b'odd-tail!'
        key = _leaf(raw)
        plan = LeafPlan(len(raw), groups=(group('tail'),))
        pieces = dict(prepare_leaf(key, raw, plan=plan))
        pieces['tail/p'] = bytes(len(pieces['tail/p']))
        calls = []

        def fetch(loc, size):
            calls.append(loc)
            return pieces[loc]

        with TemporaryDirectory() as directory:
            thin = Path(directory) / 'thin'
            with Package.create(Path(directory) / 'source') as p:
                with p.workspace(expected=p.head) as w:
                    w.put('tail', raw)
                point = p.head
                p.thin(thin, publish=lambda digest, data: self.assertEqual((digest, data), (key, raw)))
            reader = leaf_reader(authorize=lambda k: k == key, plan=lambda _: plan, fetch=fetch)
            with Package.open(thin, blocks=reader) as p:
                p.verify(expected=point)
                self.assertEqual(calls, ['tail/0', 'tail/1'])
            with self.assertRaisesRegex(ValueError, 'staged piece mismatch'):
                check_staged_piece(key, plan=plan, location='tail/p', stage='attempt-1',
                                   authorize=lambda k: k == key, fetch=fetch,
                                   authorize_target=lambda *_: True,
                                   readback=lambda loc, size: PieceReadback(key, loc, 'attempt-1', pieces[loc]))

    def test_mixed_thin_caller_staging(self):
        pages = (b'R'*PAGE, bytes(range(256))*16, b'odd-tail!')
        raw = b''.join(pages)
        keys = [_leaf(data) for data in pages]
        plans = {keys[0]: LeafPlan(PAGE, ('r0', 'r1')),
                 keys[1]: LeafPlan(PAGE, groups=(group('x'),)),
                 keys[2]: LeafPlan(9, groups=(group('y'),))}
        sources, staged = {}, {}
        targets = ('r0', 'x/0', 'y/p')
        with TemporaryDirectory() as directory:
            source, thin = Path(directory)/'source', Path(directory)/'thin'
            with Package.create(source, package_id='readback-test') as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('mixed', raw, layout='paged')
                point = p.head
                p.thin(thin, publish=lambda key, buf: sources.update(prepare_leaf(key, buf, plan=plans[key])))
            source.unlink()
            for target in targets:
                del sources[target]

            def fetch(loc, n):
                self.assertNotIn(loc, targets)
                return sources[loc]

            for key, target in zip(keys, targets):
                opts = dict(plan=plans[key], location=target, authorize=plans.__contains__, fetch=fetch)
                # Only the test caller stages; the checker reconstructs again.
                value = prepare_missing_piece(key, **opts)
                staged[target] = PieceReadback(key, target, 'stage-'+target, value)
                before = staged.copy(), sources.copy()
                check_staged_piece(key, **opts, stage='stage-'+target, authorize_target=lambda *_: True,
                                   readback=lambda loc, n: staged[loc])
                self.assertEqual(before, (staged, sources))

            # A separate synthetic view now needs each staged piece to read.
            view = {loc: item.data for loc, item in staged.items()}
            view.update({'x/1': sources['x/1'], 'y/0': sources['y/0']})

            def available(loc, n):
                if loc not in view:
                    raise Unavailable()
                return view[loc]

            reader = leaf_reader(authorize=plans.__contains__, plan=plans.__getitem__, fetch=available)
            with Package.open(thin, blocks=reader) as p:
                r = p.resolve('mixed', at=point)
                self.assertEqual(r.revision, rev)
                self.assertEqual(r.read(0, len(raw)), raw)
                self.assertEqual(r.read(2*PAGE-4, 13), raw[-13:])
                self.assertIsNone(p.block_cache_info())
                p.verify(expected=point)
                for i, target in enumerate(targets):
                    saved = view.pop(target)
                    with self.assertRaises(Unavailable):
                        r.read(i*PAGE, 1)
                    view[target] = saved
                # Leave a valid hot leaf on a different read path. Neither a missing
                # source nor a bad staged read may fall back to those resident bytes.
                p.enable_block_cache(max_bytes=PAGE, authorize=plans.__contains__, admit=lambda *_: True)
                self.assertEqual(r.read(0, 1), b'R')
                hot = p.block_cache_info()
                self.assertEqual(hot['resident'], (keys[0],))
                opts = dict(plan=plans[keys[0]], location='r0', stage='stage-r0',
                            authorize=plans.__contains__, authorize_target=lambda *_: True)

                def absent(loc, size):
                    raise Unavailable('no surviving replica')

                with self.assertRaises(Unavailable):
                    check_staged_piece(keys[0], **opts, fetch=absent, readback=self.fail)
                with self.assertRaisesRegex(ValueError, 'mismatch'):
                    check_staged_piece(keys[0], **opts, fetch=fetch,
                                       readback=lambda loc, n: replace(staged[loc], data=bytes(n)))
                self.assertEqual(p.block_cache_info(), hot)


if __name__ == '__main__':
    unittest.main()
