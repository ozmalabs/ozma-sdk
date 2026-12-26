# SPDX-License-Identifier: MIT
"""Cold growth and collapse across a full paged root, without scanning the file."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk import Package
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_layout import checked_append


class SparseReopen(unittest.TestCase):
    def test_checked_growth_punch_and_regrowth(self):
        end = 1 << 40
        for alignment in (None, 4096):
            with self.subTest(alignment=alignment), TemporaryDirectory() as tmp:
                path = Path(tmp) / 'pack'
                with Package.create(path, package_id='cold', alignment=alignment) as p:
                    with p.workspace(expected=p.head) as w:
                        w.put('x', b'')
                    with p.workspace(expected=p.head) as w:
                        rev = w.sparse_write('x', end - 2, b'AB', layout='paged',
                                             expected=p.resolve('x').revision)
                    first = Pin(p.head, 'x', 'native', rev)
                with Package.open(path, writable=True) as p:
                    grown = checked_append(p, 'cold', first, b'CD', layout='paged')
                pins = [first, grown]
                for method, args in [('punch', (end - 1, 2)), ('truncate', (end,)),
                                     ('truncate', (end + 2,))]:
                    with Package.open(path, writable=True) as p:
                        with p.workspace(expected=pins[-1].generation) as w:
                            rev = getattr(w, method)('x', *args, layout='paged', expected=pins[-1].revision)
                        pins.append(Pin(p.head, 'x', 'native', rev))
                with Package.open(path) as p:
                    p.verify(expected=pins[-1].generation)
                    for pin, tail in zip(pins, (b'AB', b'ABCD', b'A\0\0D', b'A\0', b'A\0\0\0')):
                        x = p.resolve('x', at=pin.generation)
                        self.assertEqual(x.revision, pin.revision)
                        self.assertEqual(x.size, end - 2 + len(tail))
                        self.assertEqual(x.read(end - 2, 5), tail)
