# SPDX-License-Identifier: MIT
"""Produce a compact archive and an edited aligned descendant restored to v1."""
from pathlib import Path
import sys

from ozma_sdk import Package
from ozma_sdk.ozmapack_checked_batch import checked_batch_relayout
from ozma_sdk.ozmapack_dependencies import Pin

root = Path(sys.argv[1])
keys = ('index', 'log', 'media')
shared = bytes(i % 251 for i in range(65536))
points = []


def convert(p, modes):
    head = p.head
    pairs = tuple((Pin(head, k, 'native', p.resolve(k).revision), m) for k, m in zip(keys, modes))
    result = checked_batch_relayout(p, 'checked', pairs, expected_head=head,
        authorize=lambda pkg, h, req: (pkg, h, req) == ('checked', head, pairs),
        max_bytes=2**20, max_blocks=1024, max_operations=8192, max_new_bytes=2**20)
    assert result.committed and result.estimate.items[2].estimate.unchanged
    assert [p.resolve(k).root for k in keys] == [i.estimate.root for i in result.estimate.items]
    points.append(p.head)


with Package.create(root/'original', package_id='checked') as p:
    with p.workspace(expected=p.head) as w:
        for k, tail in zip(keys, (b'i'*4097, shared[:4096], b'm'*37)):
            w.put(k, shared*2 + tail)
    points.append(p.head)
    convert(p, ('paged', 'grouped', 'stream'))
    p.verify(expected=p.head)
    p.snapshot(root/'aligned', alignment=4096)

with Package.open(root/'aligned', writable=True) as p:
    with p.workspace(expected=p.head) as w:
        w.patch('index', 65534, b'EDIT', expected=p.resolve('index').revision)
        w.append('log', b'L'*16385, layout='grouped', expected=p.resolve('log').revision)
    points.append(p.head)
    convert(p, ('grouped', 'paged', 'stream'))
    p.verify(expected=p.head)
    p.snapshot(root/'repacked', alignment=65536)

with Package.open(root/'repacked') as p:
    p.verify(expected=points[-1])
    p.standalone(root/'restored')
with Package.open(root/'restored') as p:
    p.verify(expected=points[-1])
    for point in points:
        print(point, *(p.resolve(k, at=point).root for k in keys))
