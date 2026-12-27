# SPDX-License-Identifier: MIT
"""Build a repeated-subtree fixture; model only short slices and touched pages."""
import hashlib
import json
from pathlib import Path
import sys
from ozma_sdk import Package

folder = Path(sys.argv[1])
pool = folder / 'leaves'
pool.mkdir()
page = 4096
four = 1 << 32
deep = 1 << 34
edits = [(four-2, b'first'), (deep-2, b'BRANCH'), (deep+page+10, b'end')]
points = []
with Package.create(folder/'source', package_id='sparse-test') as p:
    with p.workspace(expected=p.head) as w:
        w.put('file', b'', layout='paged')
    for off, payload in edits:
        prev = p.resolve('file').revision
        with p.workspace(expected=p.head) as w:
            w.sparse_write('file', off, payload, layout='paged', expected=prev)
        r = p.resolve('file')
        assert r.size == off + len(payload)
        points.append((p.head, r.revision, r.height, r.size))
    p.snapshot(folder/'compact')
    p.thin(folder/'thin', publish=lambda k, v: (pool/k).write_bytes(v))
assert [p[2] for p in points] == [4, 5, 5]


def model(start, size, phase):
    assert 0 <= size <= page
    result = bytearray(size)
    for offset, patch in edits[:phase+1]:
        for pos, byte in enumerate(patch, offset):
            if start <= pos < start + size:
                result[pos-start] = byte
    return bytes(result)


rows = []
with Package.open(folder/'compact') as full, Package.open(folder/'thin', blocks=lambda k: (pool/k).read_bytes()) as thin:
    for phase in (2, 1, 0):
        head, revision, height, eof = points[phase]
        readers = [p.resolve('file', at=head) for p in (full, thin)]
        assert all((r.revision, r.height, r.size) == (revision, height, eof) for r in readers)
        probes = [(0, 1), (four-5, 11), (four+1, 1), (four+2, 7), (eof-1, 9),
                  (eof, 1), (eof+1, 7), (four+1, 0), (deep-4, 12), (deep+1, 2)]
        if phase:
            probes += [(four+width-1, 3) for width in (4096, 65536, 1 << 22, 1 << 28)]
            probes += [(four+(1 << 28)-1, 3), (deep-65537, 2), (deep+page-1, 20)]
        for off, n in probes:
            end = max(off, min(eof, off+n))
            want = model(off, end-off, phase)
            assert all(r.read(off, n) == want for r in readers)
            requests = []
            pos = off
            while pos < end:
                base = pos // page * page
                length = min(page, eof-base)
                raw = model(base, length, phase)
                key = hashlib.sha256(b'\0'+raw).hexdigest()
                take = min(end, base+length)-pos
                requests.append([key, length, pos, pos-base, take])
                pos += take
            rows.append([phase, off, n, list(want), requests])
(folder/'windows.json').write_text(json.dumps([points, rows], indent=2))
