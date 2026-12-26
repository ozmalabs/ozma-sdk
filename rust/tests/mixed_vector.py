# SPDX-License-Identifier: MIT
"""Build a mixed v1 fixture for the Rust readers in a caller-owned scratch directory."""
from pathlib import Path
import sys

from ozma_sdk import Package
from ozma_sdk.ozmapack_ro import export

root = Path(sys.argv[1])
layouts = ('stream', 'paged')
ends = (4096, 65536, 4194304)
size = ends[-1] + 19
with Package.create(root / 'archive', package_id='mixed-vector') as pack:
    with pack.workspace(expected=pack.head) as w:
        for j, layout in enumerate(layouts):
            data = bytes((i + j * 71 + (i >> 12) + (i >> 16)) % 251 for i in range(size))
            w.put(layout, data[:-20], layout=layout)
            for n in (0, 1, 3, 32, 33):
                w.put(f'{layout}-{n}', bytes([65 + j]) * n, layout=layout)
        w.put('gone', b'old', layout='paged')
    # Cross the 4 MiB fanout boundary by extending each layout in place.
    with pack.workspace(expected=pack.head) as w:
        for j, layout in enumerate(layouts):
            tail = bytes((i + j * 71 + (i >> 12) + (i >> 16)) % 251 for i in range(size - 20, size))
            w.append(layout, tail, layout=layout, expected=pack.resolve(layout).revision)
    points = [pack.head]
    for step, end in enumerate(ends):
        with pack.workspace(expected=pack.head) as w:
            for j, layout in enumerate(layouts):
                w.patch(layout, end - 1, bytes([251 + j, 253 + step % 3]),
                        expected=pack.resolve(layout).revision)
            if step == 0:
                w.retire('gone')
        points.append(pack.head)
    pack.verify(expected=points[-1])
    for point in points:
        assert [pack.resolve(k, at=point).height for k in layouts] == [2, 3]
        print(point, *(pack.resolve(k, at=point).revision for k in layouts))
    pack.snapshot(root / 'aligned', alignment=4096)

with Package.open(root / 'aligned') as aligned:
    aligned.verify(expected=points[-1])
    with Package.open(root / 'archive') as compact:
        for name, src, block, compress in [('raw', compact, 4096, False),
                                            ('zip', aligned, 65536, True)]:
            info = export(src, root / name, expected=points[-1], block_size=block,
                          compress=compress)
            print(info['pin'])
