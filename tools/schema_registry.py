# SPDX-License-Identifier: MIT
"""Resolve exact identifiers from a pinned, local SDK spec directory."""
import json
from pathlib import Path


def load_registry(spec: Path) -> dict[str, Path | None]:
    """Map identifiers to files, or None for registered markers without a file."""
    spec = spec.resolve()
    registry = json.loads((spec / 'registry.json').read_text())
    index = {}
    files = set()

    def bind(identifier, path):
        if identifier in index and index[identifier] != path:
            raise ValueError(f'ambiguous identifier: {identifier}')
        index[identifier] = path

    for section, field in [('schemas', 'document'), ('documents', 'path')]:
        for row in registry[section]:
            path = None
            if field in row:
                path = (spec / row[field]).resolve()
                if not path.is_relative_to(spec) or not path.is_file():
                    raise ValueError(f'invalid registry path: {row[field]}')
                files.add(path)
            elif section == 'documents':
                raise ValueError(f'missing path: {row["id"]}')
            bind(row['id'], path)

    for path in files:
        if path.name.endswith('.schema.json'):
            bind(json.loads(path.read_text())['$id'], path)
    return index
