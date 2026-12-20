# SPDX-License-Identifier: MIT
"""Run a local, trusted report definition over pinned OzmaDS objects."""

import argparse
import json
from pathlib import Path

from ozma_sdk.ozmads_objects import Objects
from ozma_sdk.warehouse import Query, Table, Warehouse


def run(objects, spec):
    snapshots = {}
    tables = {}
    for name, source in spec['sources'].items():
        bucket = source['bucket']
        point = bucket, source.get('at')
        if point not in snapshots:
            snapshots[point] = objects.snapshot(bucket, at=point[1])
        snapshot = snapshots[point]
        tables[name] = (
            Table.json_records(snapshot, source['key'], source['columns'])
            if 'key' in source
            else Table.objects(snapshot)
        )
    return Warehouse(tables).run(
        {name: Query(**query) for name, query in spec['queries'].items()}, outputs=spec['outputs']
    )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('--recipe', type=Path, default=Path(__file__).with_name('report.json'))
    parser.add_argument('--seed', action='store_true', help='initialize a NEW disposable database')
    parser.add_argument('--publish', metavar='BUCKET')
    parser.add_argument('--expected', type=int)
    parser.add_argument('--mount', type=Path)
    args = parser.parse_args()
    if args.seed:
        args.database.touch(mode=0o600, exist_ok=False)
    if not args.database.is_file() or bool(args.publish) != (args.expected is not None):
        parser.error('supply an existing database or --seed; use --publish and --expected together')
    objects = Objects(args.database)
    if args.seed:
        for bucket in ('orders', 'catalog', 'reports'):
            objects.create(bucket)
        objects.put('orders', 'sales.json', b'[{"sku":"A","qty":2},{"sku":"B","qty":3}]', 'application/json')
        objects.put(
            'catalog',
            'prices.json',
            b'[{"sku":"A","region":"North","cents":250},{"sku":"B","region":"South","cents":100}]',
            'application/json',
        )
    report = run(objects, json.loads(args.recipe.read_bytes()))
    print(json.dumps(report.manifest, indent=2))
    for name, table in report.tables.items():
        print(name, table.columns, table.rows)
    if args.publish:
        print('Published prefix and revision:', report.publish(objects, args.publish, expected=args.expected))
    if args.mount:
        from ozma_sdk.ozmafs_fuse import mount_readonly

        mount_readonly(args.mount, report.views())
