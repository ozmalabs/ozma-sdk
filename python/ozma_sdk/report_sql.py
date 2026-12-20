# SPDX-License-Identifier: MIT
"""Bounded, read-only SQL execution over in-memory report tables."""

import re
import sqlite3
from collections.abc import Mapping

_IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z')


def _identifier(value: object) -> bool:
    return isinstance(value, str) and _IDENTIFIER.fullmatch(value) is not None


def execute(
    tables: dict[str, tuple[tuple[str, ...], tuple[tuple, ...]]],
    sql: str,
    params: dict | None = None,
    *,
    max_rows: int = 10000,
    max_steps: int = 2000000,
) -> tuple[tuple[str, ...], tuple[tuple, ...]]:
    """Execute one parameterized SELECT and return column names and rows."""
    try:
        if not isinstance(tables, Mapping):
            raise TypeError('tables must be a mapping')
        if not isinstance(sql, str) or not sql.strip():
            raise ValueError('SQL must be a non-empty string')
        if params is not None and not isinstance(params, dict):
            raise ValueError('params must be a dictionary')
        if (
            not isinstance(max_rows, int)
            or isinstance(max_rows, bool)
            or max_rows < 0
            or not isinstance(max_steps, int)
            or isinstance(max_steps, bool)
            or max_steps < 1
        ):
            raise ValueError('invalid limits')

        db = sqlite3.connect(':memory:')
        try:
            db.execute('PRAGMA temp_store=MEMORY')
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16 * 1024**2)
            db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 128 * 1024)
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            table_names = set()
            for table, definition in tables.items():
                if (
                    not _identifier(table)
                    or table.casefold() in table_names
                    or not isinstance(definition, tuple)
                    or len(definition) != 2
                ):
                    raise ValueError('invalid table definition')
                table_names.add(table.casefold())
                columns, rows = definition
                if not isinstance(columns, tuple) or not columns or any(not _identifier(c) for c in columns):
                    raise ValueError('invalid columns')
                if len({c.casefold() for c in columns}) != len(columns):
                    raise ValueError('duplicate columns')
                if not isinstance(rows, tuple):
                    raise TypeError('rows must be a tuple')
                qtable = '"' + table + '"'
                schema = ', '.join('"' + c + '"' for c in columns)
                db.execute(f'CREATE TABLE {qtable} ({schema})')
                if rows:
                    if any(not isinstance(row, tuple) or len(row) != len(columns) for row in rows):
                        raise ValueError('row width mismatch')
                    marks = ','.join('?' for _ in columns)
                    db.executemany(f'INSERT INTO {qtable} VALUES ({marks})', rows)
            remaining = max_steps

            def authorizer(action, arg1, arg2, database, source):
                allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
                recursive = getattr(sqlite3, 'SQLITE_RECURSIVE', -1)
                if action == sqlite3.SQLITE_FUNCTION and (arg2 or arg1 or '').casefold() in {
                    'load_extension',
                    'readfile',
                    'writefile',
                }:
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK if action in allowed or action == recursive else sqlite3.SQLITE_DENY

            def progress():
                nonlocal remaining
                remaining -= 1000
                return remaining < 0

            db.set_authorizer(authorizer)
            db.set_progress_handler(progress, 1000)
            cursor = db.execute(sql, params or {})
            names = tuple(item[0] for item in cursor.description or ())
            if not names:
                raise ValueError('expected a SELECT result')
            result = []
            budget = 32 * 1024**2
            for row in cursor:
                if len(result) >= max_rows:
                    raise ValueError('result row limit exceeded')
                budget -= sum(
                    len(v.encode()) if isinstance(v, str) else len(v) if isinstance(v, bytes) else 8
                    for v in row
                )
                if budget < 0:
                    raise ValueError('result byte limit exceeded')
                result.append(row)
            return names, tuple(result)
        finally:
            db.close()
    except ValueError:
        raise
    except (sqlite3.Error, TypeError, OverflowError) as exc:
        raise ValueError('invalid or disallowed report SQL') from exc
