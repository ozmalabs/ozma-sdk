# SPDX-License-Identifier: MIT
"""Build expected sequences from public package history before projection."""
from pathlib import Path
import sys
import tempfile

from ozma_sdk import Package
from ozma_sdk.ozmapack_ro import export


with tempfile.TemporaryDirectory() as tmp, Package.create(Path(tmp) / 'source') as pack:
    first = {}
    live = {}
    snapshots = []
    for step, numbers in enumerate((range(112), [0, 7, 44, 45, 89, 111, 112, 113], [7, 45, 90, 112, 114])):
        keys = [f'edge-{n:03}' for n in numbers]
        with pack.workspace(expected=pack.head) as writer:
            for n, key in reversed(list(zip(numbers, keys))):
                if (step == 1 and n < 112) or (step == 2 and n in (90, 112)):
                    writer.retire(key)
                    del live[key]
                else:
                    # 7 restores the original revision; 45 acquires a new one.
                    predicate = 'revised' if step == 2 and n == 45 else 'uses'
                    writer.relate(key, 'left', predicate, 'right')
            writer.relate(f'other-{step}', 'elsewhere', 'uses', 'unrelated')
        changes = []
        for key in sorted(keys + [f'other-{step}']):
            row = next(pack.history(key))
            assert row['generation'] == pack.head
            changes.append(row['change'])
            if key.startswith('edge-') and row['revision']:
                rev = row['revision']
                assert (rev in first) == (step == 2 and key == 'edge-007')
                first[rev] = key
                live[key] = rev
        # Projection I/O keys use first publication order; retirement changes visibility.
        edges = [rev for rev, key in first.items() if live.get(key) == rev]
        assert len(edges) == len(live)
        snapshots.append((pack.head, changes, edges))

    path = Path(tmp) / 'projection'
    pin = export(pack, path, expected=pack.head, compress=False)['pin']
    out = sys.stdout.buffer
    out.write(bytes.fromhex(pin))
    for head, changes, edges in snapshots:
        out.write(bytes.fromhex(head))
        for ids in (changes, edges):
            out.write(len(ids).to_bytes(2, 'big'))
            out.write(bytes.fromhex(''.join(ids)))
    out.write(path.read_bytes())
