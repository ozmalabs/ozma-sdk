# SPDX-License-Identifier: MIT
"""Read-only OzmaFS projections of report tables.

JSON represents SQLite BLOB values as ``{"$binary": "<base64>"}``.
CSV renders BLOBs as ``base64:<base64>``; cells beginning with spreadsheet
formula markers are prefixed by an apostrophe to prevent formula execution.
"""

import base64
import hashlib
import json
import re
import sqlite3

from .ozmafs import PinnedFile

_IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z', re.ASCII)


def _image(body):
    return PinnedFile.from_bytes('sha256:' + hashlib.sha256(body).hexdigest(), body)


def _valid_identifier(name):
    if not isinstance(name, str) or not _IDENTIFIER.fullmatch(name):
        raise ValueError('invalid report table or column identifier')
    return name


def _json_value(value):
    if isinstance(value, bytes):
        return {'$binary': base64.b64encode(value).decode('ascii')}
    return value


def _csv_value(value):
    if isinstance(value, bytes):
        value = 'base64:' + base64.b64encode(value).decode('ascii')
    elif value is None:
        value = ''
    else:
        value = str(value)
    if value.startswith(('=', '+', '-', '@', '\t', '\r')):
        value = "'" + value
    return value


def entries(tables, manifest):
    """Return manifest, SQLite, and per-table CSV/JSON files for report data."""
    if not isinstance(tables, dict) or not isinstance(manifest, dict):
        raise TypeError('tables and manifest must be dictionaries')
    manifest_body = (
        json.dumps(manifest, sort_keys=True, separators=(',', ':'), ensure_ascii=False) + '\n'
    ).encode('utf-8')
    db = sqlite3.connect(':memory:')
    result = [('manifest.json', _image(manifest_body))]
    try:
        for table_name, definition in tables.items():
            _valid_identifier(table_name)
            if not isinstance(definition, tuple) or len(definition) != 2:
                raise ValueError('table definition must contain columns and rows')
            columns, rows = definition
            if not isinstance(columns, tuple) or not columns:
                raise ValueError('table must have columns')
            for column in columns:
                _valid_identifier(column)
            if len(set(columns)) != len(columns):
                raise ValueError('duplicate column')
            quoted = ', '.join('"' + c + '"' for c in columns)
            db.execute('CREATE TABLE "' + table_name + '" (' + quoted + ')')
            if not isinstance(rows, tuple):
                raise TypeError('table rows must be a tuple')
            placeholders = ','.join('?' for _ in columns)
            for row in rows:
                if not isinstance(row, tuple) or len(row) != len(columns):
                    raise ValueError('row does not match table columns')
                if any(v is not None and type(v) not in (int, float, str, bytes) for v in row):
                    raise TypeError('unsupported SQLite scalar')
                db.execute('INSERT INTO "' + table_name + '" VALUES (' + placeholders + ')', row)
            csv_rows = [columns, *rows]
            import csv
            import io

            stream = io.StringIO(newline='')
            writer = csv.writer(stream, lineterminator='\n')
            writer.writerows(tuple(_csv_value(v) for v in row) for row in csv_rows)
            result.append(('csv/' + table_name + '.csv', _image(stream.getvalue().encode('utf-8'))))
            body = (
                json.dumps(
                    [list(columns), *[[_json_value(v) for v in row] for row in rows]],
                    ensure_ascii=False,
                    separators=(',', ':'),
                )
                + '\n'
            ).encode('utf-8')
            result.append(('json/' + table_name + '.json', _image(body)))
        result.append(('reports.sqlite', _image(db.serialize())))
    finally:
        db.close()
    return result
