# SPDX-License-Identifier: MIT
"""Pin integrated Python sources using Ozagia analysis, OzmaDS and OzmaFS."""

import sys
from pathlib import Path

from ozagia.program_graph.model import ingest
from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.ozmads_code_graph import current, read_projection
from ozma_sdk.ozmafs import PinnedFile, namespace


def witness(root):
    ledger = Ledger(root / 'ledger')
    for name in ('accounts', 'temporal', 'scenarios'):
        path = Path('python/ozma_sdk/delta_' + name + '.py')
        data = path.read_bytes()
        graph = ingest(str(path), data)
        tree = current(graph)
        point = graph['head']
        view = namespace([(str(path), PinnedFile.from_bytes(point, read_projection(graph, point)))])
        if view[str(path)].read(0, len(data) + 1) != data:
            raise ValueError('projection mismatch')
        print(
            name,
            tree['parser_status'],
            ledger.append(
                'development',
                'projection',
                {'path': str(path), 'head': point, 'parser': tree['parser_status']},
                parents=[(root / name).read_text()],
            ),
        )


if __name__ == '__main__':
    witness(Path(sys.argv[1]))
