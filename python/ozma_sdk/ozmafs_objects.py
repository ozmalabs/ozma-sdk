# SPDX-License-Identifier: MIT
"""Project an OzmaDS bucket into one read-only namespace for FUSE, Git and SQLite."""

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .ozmads_objects import EVENTUAL, STRONG, Objects
from .ozmafs import PinnedFile, namespace
from .ozmafs_views import git_repository, sqlite_file


def _paths(entries):
    # Keep simple lower-case names readable. Reserve ~keys for all other keys,
    # including files that are also a directory prefix in this particular snapshot.
    parents = set()
    names = {}
    for _, key, *_ in entries:
        parts = key.split('/')
        if len(parts) <= 64 and all(
            re.fullmatch(r'[a-z0-9_][a-z0-9_.-]{0,199}', p) and not p.endswith('.') for p in parts
        ):
            names[key] = key
            parents.update('/'.join(parts[:i]) for i in range(1, len(parts)))
    for _, key, *_ in entries:
        if key not in names or key in parents:
            encoded = key.encode().hex()
            names[key] = (
                '~keys/' + '/'.join(encoded[i : i + 128] for i in range(0, len(encoded), 128)) + '/body'
            )
    return names


def _json(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def capabilities(mode, lag_ms):
    live = {
        'consistency': mode,
        'lagMs': lag_ms,
        'availability': 'local-authority',
        'lifecycle': 'current-visible-revision',
        'fidelity': 'exact-object-body',
        'writable': True,
    }
    pinned = {
        'consistency': 'pinned',
        'availability': 'local-snapshot',
        'lifecycle': 'until-released',
        'fidelity': 'exact-object-body',
        'writable': False,
    }
    return {
        'native': dict(live),
        's3': dict(live),
        'fuse': dict(pinned),
        'sqlite': dict(pinned),
        'git': {**pinned, 'history': 'synthetic-single-commit'},
    }


@dataclass(frozen=True)
class BucketSnapshot:
    authority: str
    bucket: str
    mode: str
    lag_ms: int
    frontier: int
    entries: tuple[tuple[int, str, bytes, str, str], ...]

    def manifest(self):
        paths = _paths(self.entries)
        data = {
            'authority': self.authority,
            'bucket': self.bucket,
            'visibleRevision': self.frontier,
            'interfaces': capabilities(self.mode, self.lag_ms),
            'objects': [
                {
                    'key': key,
                    'path': paths[key],
                    'revision': seq,
                    'size': len(body),
                    'contentType': content_type,
                    'etag': tag,
                }
                for seq, key, body, content_type, tag in self.entries
            ],
        }
        return {**data, 'snapshot': 'sha256:' + hashlib.sha256(_json(data)).hexdigest()}

    def files(self):
        paths = _paths(self.entries)
        return [
            (paths[key], PinnedFile.from_bytes(f'{self.authority}:{self.bucket}:{seq}', body))
            for seq, key, body, _, _ in self.entries
        ]

    def views(self):
        files = self.files()
        manifest = self.manifest()
        entries = [
            ('manifest.json', PinnedFile.from_bytes(manifest['snapshot'], _json(manifest))),
            ('objects.sqlite', sqlite_file(files)),
        ]
        entries.extend(('objects/' + path, item) for path, item in files)
        entries.extend(('objects.git/' + path, item) for path, item in git_repository(files))
        return list(namespace(entries).items())


def object_delta(before: BucketSnapshot, after: BucketSnapshot):
    """Compare two visible states. Absence alone never grants permission to delete."""
    if (before.authority, before.bucket) != (
        after.authority,
        after.bucket,
    ) or after.frontier < before.frontier:
        raise ValueError('expected ordered snapshots of one bucket')
    manifests = before.manifest(), after.manifest()
    old, new = ({row['key']: row for row in m['objects']} for m in manifests)
    changes = []
    for key in sorted(old.keys() | new.keys()):
        if key not in old or key not in new or old[key]['revision'] != new[key]['revision']:
            changes.append({'key': key, 'before': old.get(key), 'after': new.get(key)})
    return {
        'from': manifests[0]['snapshot'],
        'to': manifests[1]['snapshot'],
        'changes': changes,
        'consistency': after.mode,
        'coverage': 'visible-endpoints-only',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('bucket')
    parser.add_argument('--mount', type=Path)
    parser.add_argument('--require', choices=[STRONG, EVENTUAL], default=STRONG)
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error('expected an existing OzmaDS object database')
    snapshot = Objects(args.database).snapshot(args.bucket, require=args.require)
    if args.mount:
        from .ozmafs_fuse import mount_readonly

        mount_readonly(args.mount, snapshot.views())
    else:
        print(json.dumps(snapshot.manifest(), indent=2))


if __name__ == '__main__':
    main()
