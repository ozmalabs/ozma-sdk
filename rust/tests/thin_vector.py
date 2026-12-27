# SPDX-License-Identifier: MIT
"""Synthetic Python thin catalog and verified reference ranges for Rust."""
import json
from pathlib import Path
import shutil
import sqlite3
import sys

from ozma_sdk import Package
from ozma_sdk.ozmapack_checked_batch import checked_batch_relayout
from ozma_sdk.ozmapack_dependencies import Pin


out = Path(sys.argv[1])
leaves = out / 'leaves'
leaves.mkdir()
page = bytes(range(256)) * 16
values = {'index': page * 65 + b'end', 'log': page * 17 + b'log', 'tiny': b'tiny'}
points = []
with Package.create(out / 'full', package_id='thin-vector') as p:
    with p.workspace(expected=p.head) as w:
        for name, data in values.items():
            w.put(name, data)
    points.append((p.head, values.copy()))
    for index, log in [('paged', 'grouped'), ('grouped', 'stream')]:
        head = p.head
        requests = tuple((Pin(head, name, 'native', p.resolve(name).revision), layout)
                         for name, layout in [('index', index), ('log', log)])
        result = checked_batch_relayout(
            p, 'thin-vector', requests, expected_head=head,
            authorize=lambda *args: args == ('thin-vector', head, requests),
            max_bytes=1048576, max_blocks=1024, max_operations=16384, max_new_bytes=1048576)
        assert result.committed
        points.append((p.head, values.copy()))
        if index == 'paged':
            with p.workspace(expected=p.head) as w:
                w.punch('index', 4094, 8196, layout=index, expected=p.resolve('index').revision)
                w.append('log', b'next', layout=log, expected=p.resolve('log').revision)
            values['index'] = values['index'][:4094] + bytes(8196) + values['index'][12290:]
            values['log'] += b'next'
            points.append((p.head, values.copy()))
    p.verify(expected=p.head)
    p.thin(out / 'thin', publish=lambda key, raw: (leaves / key).write_bytes(raw))

rows = []
with Package.open(out / 'thin', blocks=lambda key: (leaves / key).read_bytes()) as p:
    for generation, (point, model) in enumerate(points):
        for name, data in model.items():
            r = p.resolve(name, at=point)
            assert r.read(0, r.size) == data
            ranges = [(0, len(data)), (1, 0), (len(data)-2, 9), (len(data)+1, 2)]
            if name != 'tiny':
                ranges.extend((edge-3, 10) for edge in (4096, 8192, 16384, 65536, 262144) if edge < len(data))
            for offset, count in ranges:
                assert r.read(offset, count) == data[offset:offset+count]
            (out / f'{generation}-{name}').write_bytes(data)
            rows.append([generation, point, name, r.revision, ranges])
            if generation == 1 and name == 'index':
                branch = r.root
                assert r.height == 2
for problem in ('missing', 'corrupt', 'child'):
    dest = out / problem
    shutil.copyfile(out / 'thin', dest)
    db = sqlite3.connect(dest)
    with db:
        if problem == 'corrupt':
            assert db.execute('UPDATE blocks SET data=? WHERE hash=?', (b'bad', branch)).rowcount == 1
        else:
            target = branch
            if problem == 'child':
                raw, = db.execute('SELECT data FROM blocks WHERE hash=?', (branch,)).fetchone()
                target = json.loads(raw)[1][0][0]
            assert db.execute('DELETE FROM blocks WHERE hash=?', (target,)).rowcount == 1
    db.close()
print(json.dumps(rows))
