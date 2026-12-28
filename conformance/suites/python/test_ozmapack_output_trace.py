# SPDX-License-Identifier: MIT
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ozma_sdk import Package
from ozma_sdk.ozmapack import CHUNK, Workspace, _block_record, _leaf
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_disk import Volume
from ozma_sdk.ozmapack_output_comparison import Emission, Limits
from ozma_sdk.ozmapack_output_trace import TraceRequest, publish_traced_edit


class OutputTrace(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def seed(self, data=b'', layout='stream', alignment=None):
        path = self.root / str(len(list(self.root.iterdir())))
        p = self.enterContext(Package.create(path, package_id='demo', alignment=alignment))
        with p.workspace(expected=p.head) as w:
            rev = w.put('x', data, rep='alt', layout=layout)
        q = TraceRequest('demo', Pin(p.head, 'x', 'alt', rev), layout, 'append', (b'a',),
                         Limits(4096, 1 << 24, 4096, 1 << 24), 4096, 1 << 24)
        return p, q

    def test_append_order_repeats_and_serialized_branch(self):
        block = b'x' * CHUNK
        pair = (_leaf(block), CHUNK)
        branch, _, raw = _block_record(None, [pair] * 3)
        for alignment in (None, 4096):
            p, q = self.seed(alignment=alignment)
            q = replace(q, operands=(block * 3,), limits=Limits(2, 2*CHUNK, 2, CHUNK+len(raw)))
            result = publish_traced_edit(p, q, max_emissions=4)
            self.assertEqual(result.outputs, (Emission(pair[0], True, CHUNK),
                                             Emission(pair[0], False, CHUNK),
                                             Emission(pair[0], False, CHUNK),
                                             Emission(branch, True, len(raw))))
            self.assertEqual(result.output_cost, Limits(2, 2*CHUNK, 2, CHUNK+len(raw)))
            self.assertEqual(result.before, q.pin)
            self.assertEqual(result.after, Pin(p.head, 'x', 'alt', p.resolve('x', 'alt').revision))
            self.assertEqual(result.authority, 'none')
            self.assertIs(type(result.outputs), tuple)
            with self.assertRaises(FrozenInstanceError):
                result.outputs = ()
            with self.assertRaises(FrozenInstanceError):
                result.outputs[0].size = 1

    def test_writers_equivalent_to_untraced_history(self):
        for alignment in (None, 4096):
            for layout in ('stream', 'grouped', 'paged'):
                p, q = self.seed(b'abc', layout, alignment)
                other, _ = self.seed(b'abc', layout, alignment)
                body = b'abc'
                for op, args, expected in [('append', (b'd',), b'abcd'), ('sparse_write', (1, b'Z'), b'aZcd'),
                                           ('punch', (2, 1), b'aZ\0d'), ('truncate', (2,), b'aZ')]:
                    with self.subTest(alignment=alignment, layout=layout, op=op):
                        q = replace(q, operation=op, operands=args, **({} if op == 'append' else
                                    dict(max_nodes=4096, max_rebuild_edges=4096)))
                        seen = set(k for k, in p.db.execute('SELECT hash FROM blocks'))
                        trace = publish_traced_edit(p, q, max_emissions=3)
                        with other.workspace(expected=q.pin.generation) as w:
                            self.assertFalse(hasattr(w, '_output_recorder'))
                            opts = dict(rep='alt', expected=q.pin.revision, max_edges=4096, max_leaf_bytes=1 << 24)
                            if op == 'append':
                                w.bounded_append('x', *args, layout=layout, **opts)
                            else:
                                getattr(w, layout+'_'+op)('x', *args, max_nodes=4096, max_rebuild_edges=4096, **opts)
                        self.assertEqual(p.head, other.head)
                        self.assertEqual(p.resolve('x', 'alt').read(0, len(expected)), expected)
                        self.assertEqual(p.resolve('x', 'alt', at=q.pin.generation).read(0, len(body)), body)
                        records = [_block_record(expected, None)]
                        for _ in range({'stream': 0, 'paged': 1, 'grouped': 2}[layout]):
                            records.append(_block_record(None, [records[-1][:2]]))
                        self.assertEqual(trace.outputs, tuple(Emission(k, k not in seen, len(raw))
                                                              for k, _, raw in records))
                        self.assertEqual(trace.after.generation, p.head)
                        body, q = expected, replace(q, pin=trace.after)
                p.verify(expected=p.head)

    def test_zero_emissions_and_empty_block(self):
        p, q = self.seed(b'a' * (2*CHUNK))
        q = replace(q, operation='truncate', operands=(CHUNK,), max_nodes=8, max_rebuild_edges=8)
        first = publish_traced_edit(p, q, max_emissions=0)
        self.assertEqual(first.outputs, ())
        self.assertEqual(first.output_cost, Limits(0, 0, 0, 0))
        q = replace(q, pin=first.after, operands=(0,), limits=Limits(0, 0, 1, 0))
        second = publish_traced_edit(p, q, max_emissions=1)
        self.assertEqual(second.outputs, (Emission(_leaf(b''), True, 0),))
        self.assertEqual(second.output_cost, Limits(0, 0, 1, 0))
        up = publish_traced_edit(p, replace(q, pin=second.after, operands=(1,), limits=Limits(1, 1, 1, 1)),
                                 max_emissions=1)
        down = publish_traced_edit(p, replace(q, pin=up.after, limits=Limits(1, 0, 0, 0)), max_emissions=1)
        self.assertEqual(down.outputs, (Emission(_leaf(b''), False, 0),))
        self.assertEqual(down.output_cost, Limits(1, 0, 0, 0))

    def test_late_errors_escape_and_cannot_supply_a_receipt(self):
        for alignment in (None, 4096):
            p, q = self.seed(alignment=alignment)
            q = replace(q, operands=(b'x' * (2*CHUNK),))
            initial = set(p.db.execute('SELECT hash FROM blocks'))
            results = []
            for cap, limits, why in [(0, q.limits, 'output trace'), (2, q.limits, 'output trace'),
                                     (3, replace(q.limits, max_comparisons=0), 'comparison count'),
                                     (3, replace(q.limits, max_comparison_bytes=CHUNK-1), 'comparison byte'),
                                     (3, replace(q.limits, max_new_blocks=1), 'new block count'),
                                     (3, replace(q.limits, max_new_bytes=CHUNK), 'new block byte')]:
                with self.assertRaisesRegex(ValueError, why+' limit'):
                    results.append(publish_traced_edit(p, replace(q, limits=limits), max_emissions=cap))
                self.assertEqual(p.head, q.pin.generation)
                self.assertEqual(set(p.db.execute('SELECT hash FROM blocks')), initial)
            with p.workspace(expected=p.head) as w:
                w.put('marker', b'after failure')
            self.assertEqual(results, [])
            self.assertEqual(p.resolve('x', 'alt').revision, q.pin.revision)
            q = replace(q, pin=replace(q.pin, generation=p.head), operands=(b'y',))
            self.assertEqual(publish_traced_edit(p, q, max_emissions=1).outputs,
                             (Emission(_leaf(b'y'), True, 1),))

    def test_rejected_inputs_and_source(self):
        p, q = self.seed(b'a')
        for cap in (True, -1, 4097, 0.5):
            with self.assertRaises(ValueError):
                publish_traced_edit(p, q, max_emissions=cap)
        for bad in (replace(q, package='wrong'), replace(q, pin=replace(q.pin, generation='0'*64)),
                    replace(q, pin=replace(q.pin, revision='0'*64)), replace(q, operation='put'),
                    replace(q, layout='auto'), replace(q, operands=(bytearray(b'a'),)),
                    replace(q, max_leaf_bytes=0), replace(q, max_nodes=1),
                    replace(q, limits=replace(q.limits, max_new_bytes=None)),
                    replace(q, operation='punch', operands=(0, 1)),
                    replace(q, operation='sparse_write', operands=(0, b'a'), max_nodes=1, max_rebuild_edges=1)):
            with self.assertRaises(ValueError):
                publish_traced_edit(p, bad, max_emissions=8)
            self.assertEqual(p.head, q.pin.generation)
        with p.workspace(expected=p.head) as w:
            with self.assertRaises(ValueError):
                publish_traced_edit(p, q, max_emissions=1)
            w.put('marker', b'only')
        self.assertEqual(p.resolve('x', 'alt').revision, q.pin.revision)

    def test_swallowed_store_failure_cannot_publish_a_trace(self):
        p, q = self.seed()
        append = Workspace._append_tail

        def swallow(w, *args, **kwargs):
            revision = append(w, *args, **kwargs)
            try:
                kwargs['store'](b'x')  # exceeds the single reserved trace slot
            except ValueError:
                pass
            return revision

        with patch.object(Workspace, '_append_tail', swallow), self.assertRaisesRegex(ValueError, 'incomplete output'):
            publish_traced_edit(p, q, max_emissions=1)
        self.assertEqual(p.head, q.pin.generation)
        self.assertEqual(p.resolve('x', 'alt').size, 0)

    def test_trace_capacity_boundary(self):
        p, q = self.seed()
        for cap in (-1, 4097):
            with self.assertRaisesRegex(ValueError, 'trace ceiling'):
                publish_traced_edit(p, q, max_emissions=cap)
        self.assertEqual(publish_traced_edit(p, q, max_emissions=4096).outputs,
                         (Emission(_leaf(b'a'), True, 1),))

    def test_publication_failure_after_temporary_commit(self):
        p, q = self.seed(b'x' * CHUNK, alignment=4096)
        # The duplicate leaf hits; leave room for the branch but not the catalog.
        q = replace(q, operands=(b'x' * CHUNK,))
        results = []
        with self.assertRaisesRegex(ValueError, 'file byte limit'):
            results.append(publish_traced_edit(p, q, max_emissions=4, max_file_bytes=p.volume.end+4096))
        self.assertFalse(p.writable)
        self.assertEqual(results, [])
        with Package.open(p.path) as reopened:
            self.assertEqual(reopened.head, q.pin.generation)
            reopened.verify(expected=reopened.head)

    def test_unlock_failure_after_publication(self):
        p, q = self.seed(alignment=4096)
        original = Volume.unlock
        def fail(volume):
            original(volume)
            raise OSError('unlock failure')
        results = []
        with patch.object(Volume, 'unlock', fail), self.assertRaisesRegex(OSError, 'unlock failure'):
            results.append(publish_traced_edit(p, q, max_emissions=1))
        self.assertEqual(results, [])
        with Package.open(p.path) as reopened:
            self.assertNotEqual(reopened.head, q.pin.generation)
            self.assertEqual(reopened.resolve('x', 'alt').read(0, 1), b'a')

    def test_lost_reply_and_identical_later_writer_leave_same_history(self):
        from shutil import copyfile

        seed, q = self.seed(b'first', alignment=4096)
        paths = (self.root/'after', self.root/'before')
        for path in paths:
            copyfile(seed.path, path)

        unlock = Volume.unlock
        def after_publish(volume):
            unlock(volume)
            raise OSError('lost reply')

        # The caller gets no receipt in either case. Only one first attempt
        # published; a different writer supplies the same change in the other.
        with Package.open(paths[0], writable=True) as p:
            with patch.object(Volume, 'unlock', after_publish), self.assertRaises(OSError):
                publish_traced_edit(p, q, max_emissions=1)
        with Package.open(paths[1], writable=True) as p:
            with patch.object(Volume, 'publish', side_effect=OSError('lost reply')), self.assertRaises(OSError):
                publish_traced_edit(p, q, max_emissions=1)
        with Package.open(paths[1], writable=True) as other:
            other.verify(expected=q.pin.generation)
            written = publish_traced_edit(other, q, max_emissions=1)

        histories = []
        for path in paths:
            with Package.open(path, writable=True) as p:
                p.verify(expected=written.after.generation)
                with p.workspace(expected=p.head) as w:
                    w.put('x', b'first', rep='alt')
                self.assertEqual(p.resolve('x', 'alt').revision, q.pin.revision)
                self.assertNotEqual(p.head, q.pin.generation)
            with Package.open(path) as p:
                p.verify(expected=p.head)
                history = list(p.history('x', 'alt'))
                self.assertEqual(history[1]['generation'], written.after.generation)
                self.assertEqual(history[1]['revision'], written.after.revision)
                histories.append(history)
        self.assertEqual(*histories)

    def test_identical_appends_differ_only_in_request_fingerprint(self):
        p, q = self.seed()
        other, other_q = self.seed()
        first = publish_traced_edit(p, q, max_emissions=1)
        second = publish_traced_edit(other, other_q, max_emissions=2)
        self.assertEqual(first.before, second.before)
        self.assertEqual(first.after, second.after)
        self.assertEqual(first.outputs, second.outputs)
        self.assertEqual(first.outputs, (Emission(_leaf(b'a'), True, 1),))

        self.assertNotEqual(first.fingerprint, second.fingerprint)

    def test_append_then_truncate_to_zero_reuses_empty_leaf(self):
        p, q = self.seed()
        first = publish_traced_edit(p, q, max_emissions=1)
        self.assertEqual(first.output_cost, Limits(0, 0, 1, 1))
        second = publish_traced_edit(p, replace(q, operation='truncate', operands=(0,),
                                                max_nodes=8, max_rebuild_edges=8, pin=first.after),
                                     max_emissions=1)
        self.assertEqual(second.output_cost, Limits(1, 0, 0, 0))
        self.assertEqual(p.head, second.after.generation)
