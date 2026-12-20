# SPDX-License-Identifier: MIT
"""OzmaDS local analytical compute over explicit, immutable input points."""

import base64
import hashlib
import json
import math
import re
import sqlite3
from concurrent.futures import FIRST_COMPLETED, Executor, wait
from dataclasses import dataclass
from graphlib import TopologicalSorter
from types import MappingProxyType

from . import report_sql, report_views
from .ozmads_objects import MAX_BODY


def _name(name):
    if (
        not isinstance(name, str)
        or not re.fullmatch('[A-Za-z_][A-Za-z_0-9]{0,95}', name)
        or name.casefold().startswith('sqlite_')
    ):
        raise ValueError('expected a portable SQL identifier')
    return name


def _scalar(value):
    if value is None or type(value) in (str, bytes):
        return value
    if type(value) is int and -(2**63) <= value < 2**63:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError('expected a finite SQLite scalar')


def _digest(value):
    def binary(data):
        return {'$binary': base64.b64encode(data).decode('ascii')}

    return (
        'sha256:'
        + hashlib.sha256(
            json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':'), default=binary).encode()
        ).hexdigest()
    )


@dataclass(frozen=True)
class Table:
    point: str
    columns: tuple
    rows: tuple
    consistency: str = 'pinned'

    def __post_init__(self):
        columns = tuple(_name(name) for name in self.columns)
        if not columns or len({c.lower() for c in columns}) != len(columns):
            raise ValueError('use distinct column names; alias computed expressions')
        if not all(isinstance(s, str) and s for s in (self.point, self.consistency)):
            raise ValueError('point and consistency required')
        rows = tuple(tuple(_scalar(v) for v in row) for row in self.rows)
        if any(len(row) != len(columns) for row in rows):
            raise ValueError('unexpected table row width')
        object.__setattr__(self, 'columns', columns)
        object.__setattr__(self, 'rows', rows)

    @classmethod
    def objects(cls, snapshot, *, include_body=False):
        manifest = snapshot.manifest()
        columns = ('key', 'revision', 'size', 'content_type', 'etag') + (('body',) if include_body else ())
        rows = (
            (key, seq, len(body), content_type, tag) + ((body,) if include_body else ())
            for seq, key, body, content_type, tag in snapshot.entries
        )
        return cls(manifest['snapshot'], columns, rows, snapshot.mode)

    @classmethod
    def records(cls, point, columns, records):
        columns = tuple(columns)
        return cls(point, columns, (tuple(r[c] for c in columns) for r in records))

    @classmethod
    def json_records(cls, snapshot, key, columns):
        for seq, name, body, _, _ in snapshot.entries:
            if name == key:
                data = json.loads(body)
                if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
                    raise ValueError('expected a JSON array of records')
                columns = tuple(columns)
                return cls(
                    f'{snapshot.authority}:{snapshot.bucket}:{seq}',
                    columns,
                    (tuple(r[c] for c in columns) for r in data),
                    snapshot.mode,
                )
        raise ValueError('object missing from selected snapshot')


@dataclass(frozen=True)
class Query:
    inputs: tuple[str, ...]
    sql: str
    params: dict | None = None


class Result:
    def __init__(self, tables, manifest):
        self.tables = MappingProxyType(tables)
        self._manifest = json.dumps(manifest, sort_keys=True)

    @property
    def manifest(self):
        return json.loads(self._manifest)

    def views(self):
        return report_views.entries({k: (v.columns, v.rows) for k, v in self.tables.items()}, self.manifest)

    def publish(self, objects, bucket, *, expected):
        """Atomically write a uniquely named bundle into a strong destination bucket."""
        prefix = 'reports/' + self.manifest['id'].split(':')[1] + '/'
        types = {'json': 'application/json', 'csv': 'text/csv', 'sqlite': 'application/vnd.sqlite3'}
        edits = {}
        for path, item in self.views():
            if item.size > MAX_BODY:
                raise ValueError('report exceeds object budget')
            edits[prefix + path] = item.read(0, item.size), types[path.rsplit('.', 1)[1]]
        return prefix, objects.put_batch(bucket, edits, expected=expected)


class Warehouse:
    """Independent compute limits. Branches share frozen tables until explicitly rebound."""

    def __init__(self, tables, *, max_rows=10000, max_steps=2000000):
        self.tables = MappingProxyType(dict(tables))
        if not all(isinstance(table, Table) for table in self.tables.values()):
            raise TypeError('warehouse requires pinned Table inputs')
        if len({_name(k).lower() for k in tables}) != len(tables):
            raise ValueError('duplicate source')
        self.max_rows = max_rows
        self.max_steps = max_steps

    def fork(self, **overrides):
        return Warehouse({**self.tables, **overrides}, max_rows=self.max_rows, max_steps=self.max_steps)

    def run(self, queries, *, outputs=None, executor: Executor | None = None, execute=None):
        """Evaluate the requested report dependency closure, optionally concurrently."""
        execute = report_sql.execute if execute is None else execute
        names = [*self.tables, *queries]
        if len({_name(k).lower() for k in names}) != len(names):
            raise ValueError('duplicate relation name')
        outputs = tuple(queries if outputs is None else outputs)
        if not outputs or not set(outputs) <= queries.keys():
            raise ValueError('select at least one defined report')
        pending = list(outputs)
        graph = {}
        while pending:
            name = pending.pop()
            if name in graph:
                continue
            if name in self.tables:
                graph[name] = ()
            elif name in queries:
                graph[name] = tuple(queries[name].inputs)
                pending.extend(graph[name])
            else:
                raise ValueError(f'unknown relation {name}')
        order = tuple(TopologicalSorter(graph).static_order())
        tables, sources, steps = {}, {}, {}
        if executor is None:
            for name in order:
                if name in self.tables:
                    table = self.tables[name]
                    sources[name] = {
                        'point': table.point,
                        'consistency': table.consistency,
                        'digest': _digest([table.columns, table.rows]),
                    }
                else:
                    query = queries[name]
                    params = {_name(k): _scalar(v) for k, v in (query.params or {}).items()}
                    inputs = {k: (tables[k].columns, tables[k].rows) for k in graph[name]}
                    columns, rows = execute(
                        inputs, query.sql, params, max_rows=self.max_rows, max_steps=self.max_steps
                    )
                    step = {
                        'inputs': list(graph[name]),
                        'recipe': _digest([query.sql, params]),
                        'result': _digest([columns, rows]),
                        'rows': len(rows),
                        'columns': list(columns),
                    }
                    steps[name] = step
                    table = Table(_digest([step, {k: tables[k].point for k in inputs}]), columns, rows)
                tables[name] = table
        else:
            remaining = set(graph)
            futures = {}
            try:
                while remaining or futures:
                    ready = [n for n in order if n in remaining and all(dep in tables for dep in graph[n])]
                    for name in ready:
                        remaining.remove(name)
                        if name in self.tables:
                            table = self.tables[name]
                            sources[name] = {
                                'point': table.point,
                                'consistency': table.consistency,
                                'digest': _digest([table.columns, table.rows]),
                            }
                            tables[name] = table
                        else:
                            query = queries[name]
                            params = {_name(k): _scalar(v) for k, v in (query.params or {}).items()}
                            inputs = {k: (tables[k].columns, tables[k].rows) for k in graph[name]}
                            futures[
                                executor.submit(
                                    execute,
                                    inputs,
                                    query.sql,
                                    params,
                                    max_rows=self.max_rows,
                                    max_steps=self.max_steps,
                                )
                            ] = (name, inputs, query, params)
                    if futures:
                        completed, _ = wait(futures, return_when=FIRST_COMPLETED)
                        for future in completed:
                            name, inputs, query, params = futures.pop(future)
                            columns, rows = future.result()
                            step = {
                                'inputs': list(graph[name]),
                                'recipe': _digest([query.sql, params]),
                                'result': _digest([columns, rows]),
                                'rows': len(rows),
                                'columns': list(columns),
                            }
                            steps[name] = step
                            tables[name] = Table(
                                _digest([step, {k: tables[k].point for k in inputs}]), columns, rows
                            )
            except BaseException:
                for future in futures:
                    future.cancel()
                raise
        manifest = {
            'engine': 'sqlite/' + sqlite3.sqlite_version,
            'consistency': 'input-vector',
            'sources': sources,
            'steps': steps,
            'outputs': list(outputs),
        }
        manifest['id'] = _digest(manifest)
        return Result({k: tables[k] for k in outputs}, manifest)
