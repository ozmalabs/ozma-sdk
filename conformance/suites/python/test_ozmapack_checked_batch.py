# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_checked_batch as api
from ozma_sdk.ozmapack import Workspace
from ozma_sdk.ozmapack_batch_relayout import estimate_batch_relayout
from ozma_sdk.ozmapack_dependencies import Pin
from test_ozmapack_layouts import MemoryPack


LIMITS = dict(max_bytes=8*1024**2, max_blocks=4096, max_operations=65536, max_new_bytes=8*1024**2)
DATA = b'z'*65536 + b'xyz'


def seed(p):
    with p.workspace(expected=p.head) as w:
        revs = [w.put('file', DATA, rep=rep, metadata={'id':rep}) for rep in ('b', 'skip', 'a')]
    return [(Pin(p.head, 'file', rep, rev), mode) for rep, rev, mode in
            zip(('b', 'skip', 'a'), revs, ('paged', 'stream', 'grouped'))]


def run_batch(p, req, **changes):
    opts = dict(expected_head=req[0][0].generation, authorize=lambda *_: True, **LIMITS)
    return api.checked_batch_relayout(p, p.id, req, **(opts | changes))


class CheckedRelayout(unittest.TestCase):
    def test_aligned_file_limit_includes_reused_batch_catalog(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'pack'
            with Package.create(path, alignment=65536) as p:
                req = seed(p)
                converted = run_batch(p, req)
                unchanged = [(pin, mode) for pin, (_, mode) in zip(converted.pins, req)]
                back = [(pin, 'stream') for pin in converted.pins]
                with self.assertRaisesRegex(ValueError, 'invalid file byte limit'):
                    run_batch(p, unchanged, max_file_bytes=False, authorize=self.fail)
                self.assertFalse(run_batch(p, unchanged, max_file_bytes=0).committed)
                size = path.stat().st_size
                approvals = []
                def approve(package, head, requests):
                    approvals.append((package, head, requests))
                    return True
                with self.assertRaisesRegex(ValueError, '^file byte limit$'):
                    run_batch(p, back, max_new_bytes=0, max_file_bytes=size, authorize=approve)
                self.assertEqual(approvals, [(p.id, converted.head, tuple(back))] * 2)
                self.assertEqual(path.stat().st_size, size)
                self.assertFalse(p.writable)
            with Package.open(path, writable=True) as p:
                p.verify(expected=converted.head)
                restored = run_batch(p, back, max_new_bytes=0, max_file_bytes=size + 2**20)
                self.assertEqual([pin.revision for pin in restored.pins], [pin.revision for pin, _ in req])
                p.verify(expected=restored.head)

    def test_compact_file_limit_refused_before_approval(self):
        with MemoryPack() as p:
            with self.assertRaisesRegex(ValueError, 'requires aligned'):
                run_batch(p, seed(p), max_file_bytes=2**20, authorize=self.fail)

    def test_order_skip_reopen_and_reuse(self):
        for alignment in (None, 4096, 65536):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'pack'
                with Package.create(path, alignment=alignment) as p:
                    req = seed(p)
                    calls = []
                    original = Workspace.relayout
                    def observe(w, *args, **kwargs):
                        calls.append(kwargs['rep'])
                        return original(w, *args, **kwargs)
                    with patch.object(Workspace, 'relayout', observe), patch.object(p, 'workspace', wraps=p.workspace) as ws:
                        result = run_batch(p, req, evidence={'reason':'fixed'})
                        self.assertEqual(ws.call_count, 1)
                    self.assertEqual(calls, ['b', 'a'])
                    self.assertTrue(result.committed)
                    self.assertEqual(result.head, p.head)
                    self.assertEqual(result.pins[1].revision, req[1][0].revision)
                    self.assertEqual(next(p.history('file', 'a'))['evidence'], {'reason':'fixed'})
                    self.assertEqual(p.verify()['changes'], 5)
                    same = [(pin, mode) for pin, (_, mode) in zip(result.pins, req)]
                    with patch.object(p, 'workspace', side_effect=AssertionError('empty workspace')):
                        noop = run_batch(p, same, max_new_bytes=0)
                    self.assertFalse(noop.committed)
                    self.assertEqual(noop.pins, result.pins)
                    back = run_batch(p, [(pin, 'stream') for pin in result.pins], max_new_bytes=0)
                    self.assertTrue(back.committed)
                    self.assertEqual(back.estimate.new_bytes, 0)
                    self.assertEqual([x.revision for x in back.pins], [x.revision for x, _ in req])
                with Package.open(path) as p:
                    self.assertEqual(p.verify(expected=back.head)['changes'], 7)
                    for pins in ([x for x, _ in req], result.pins, back.pins):
                        for pin in pins:
                            r = p.resolve(pin.resource, pin.representation, at=pin.generation)
                            self.assertEqual((r.revision, r.metadata, r.read(0,len(DATA))),
                                             (pin.revision, {'id':pin.representation}, DATA))
                    with self.assertRaisesRegex(ValueError, 'idle writable'):
                        run_batch(p, req)

    def test_authorization_preflight_and_caller_ownership(self):
        with MemoryPack() as p:
            req = seed(p)
            cost = estimate_batch_relayout(p, p.id, req, expected_head=p.head, **LIMITS)
            with patch.object(p, 'workspace', side_effect=AssertionError('early entry')):
                with patch.object(p, 'block', self.fail), self.assertRaises(PermissionError):
                    run_batch(p, req, authorize=lambda *_: 1)
                approvals = iter((True, False))
                def grant(package, head, order):
                    self.assertEqual((package, head, order), (p.id, p.head, tuple(req)))
                    return next(approvals)
                with self.assertRaises(PermissionError):
                    run_batch(p, req, authorize=grant)
                with self.assertRaisesRegex(ValueError, 'batch new byte limit'):
                    run_batch(p, req, max_new_bytes=cost.new_bytes-1)
                with self.assertRaisesRegex(ValueError, 'duplicate binding'):
                    run_batch(p, req*2)
                with self.assertRaisesRegex(ValueError, 'revision mismatch'):
                    run_batch(p, req[:2]+[(replace(req[2][0],revision='0'*64),'paged')])
                with self.assertRaisesRegex(ValueError, 'wrong package'):
                    api.checked_batch_relayout(p, 'wrong', req, expected_head=p.head, authorize=self.fail, **LIMITS)
                with patch.object(p, 'blocks', self.fail), self.assertRaisesRegex(ValueError, 'idle writable'):
                    run_batch(p, req)
                with self.assertRaises(TypeError):
                    run_batch(p, req, estimate=cost)
            with p.workspace(expected=p.head) as w:
                w.put('before', b'b')
                with self.assertRaisesRegex(ValueError, 'idle writable'):
                    run_batch(p, req)
                w.put('after', b'a')
            with self.assertRaisesRegex(ValueError, 'stale generation'):
                run_batch(p, req)
            self.assertEqual(p.verify()['changes'], 5)

    def test_every_locked_source_checked_before_first_store(self):
        with MemoryPack() as p:
            req = seed(p)
            resolve = p.resolve
            before = p.verify()
            for rep in ('skip', 'a'):
                def changed(key, representation, **kw):
                    r = resolve(key, representation, **kw)
                    if p.db.in_transaction and representation == rep:
                        r.revision = '0'*64
                    return r
                with patch.object(p, 'resolve', changed), patch.object(Workspace, '_store', self.fail):
                    with self.assertRaisesRegex(ValueError, 'changed source binding'):
                        run_batch(p, req)
                self.assertEqual(p.verify(), before)

    def test_failed_second_target_and_wrong_staged_tree(self):
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp)/'pack'
                with Package.create(path, alignment=alignment) as p:
                    req = seed(p)
                    prior = p.verify()
                    original = Workspace.relayout
                    for fault in ('exception', 'wrong layout', 'extra'):
                        def fail(w, *args, **kwargs):
                            if kwargs['rep']=='a':
                                self.assertEqual(list(w.pending), [('file','b')])
                                if fault=='exception':
                                    raise RuntimeError('second target')
                                if fault=='wrong layout':
                                    kwargs['layout']='paged'
                                else:
                                    w.put('unexpected', b'x')
                            return original(w, *args, **kwargs)
                        with patch.object(Workspace, 'relayout', fail):
                            with self.assertRaisesRegex((ValueError, RuntimeError), 'second target|estimated revision|unexpected staged'):
                                run_batch(p, req)
                        self.assertEqual(p.verify(), prior)
                with Package.open(path, writable=True) as p:
                    self.assertEqual(p.verify(), prior)
                    self.assertTrue(run_batch(p, req).committed)

    def test_competing_publication_and_same_head_writes(self):
        for kind in ('compact', 'aligned', 'same-head'):
            with self.subTest(kind=kind), TemporaryDirectory() as tmp:
                path = Path(tmp)/'pack'
                with Package.create(path, alignment=4096 if kind=='aligned' else None) as p:
                    req = seed(p)
                    workspace = p.workspace
                    def race(**kwargs):
                        if kind=='same-head':
                            db = sqlite3.connect(path, isolation_level=None)
                            try:
                                db.execute('UPDATE package SET id=?', ('temporary',))
                                db.execute('UPDATE package SET id=?', (p.id,))
                            finally:
                                db.close()
                        else:
                            with Package.open(path, writable=True) as other:
                                with other.workspace(expected=other.head) as w:
                                    w.put('new', b'other')
                        return workspace(**kwargs)
                    with patch.object(p, 'workspace', race), patch.object(Workspace, 'relayout', self.fail):
                        with self.assertRaisesRegex(ValueError, 'stale|catalog changed'):
                            run_batch(p, req)
                with Package.open(path) as p:
                    for pin, _ in req:
                        self.assertEqual(p.resolve(pin.resource, pin.representation).revision, pin.revision)
                    p.verify()
