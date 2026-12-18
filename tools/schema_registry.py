# SPDX-License-Identifier: MIT
"""Resolve exact identifiers from a pinned, local SDK spec directory."""
import json
from pathlib import Path


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def load_registry(spec: Path) -> dict[str, Path | None]:
    """Map identifiers to files, or None for registered markers without a file."""
    spec = spec.resolve()
    registry = json.loads((spec / 'registry.json').read_text(), object_pairs_hook=_unique_object)
    index = {}
    files = set()
    schemas = set()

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
                if section == 'schemas':
                    schemas.add(path)
            elif section == 'documents':
                raise ValueError(f'missing path: {row["id"]}')
            bind(row['id'], path)

    for path in files:
        if path in schemas or path.name.endswith('.schema.json'):
            identifier = json.loads(path.read_text(), object_pairs_hook=_unique_object).get('$id')
            if not isinstance(identifier, str) or not identifier:
                raise ValueError(f'schema without $id: {path.relative_to(spec)}')
            bind(identifier, path)
    return index
