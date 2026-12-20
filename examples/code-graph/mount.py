#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only Linux FUSE example over explicitly selected OzmaDS code points."""

import argparse
import hashlib
import json
import os
from pathlib import Path

from ozma_sdk.ozmads_code_graph import read_projection
from ozma_sdk.change_ir_git import read_file
from ozma_sdk.ozmafs import PinnedFile, namespace
from ozma_sdk.ozmafs_fuse import mount_readonly

MAX_BYTES = 64 * 1024 * 1024


def snapshot(graphs, files, git_files=()):
    """Resolve every point before mounting. Never derive filenames from a payload."""
    result = []
    remaining = MAX_BYTES
    if not 1 <= len(graphs) + len(files) + len(git_files) <= 256:
        raise ValueError('select 1 to 256 files')
    entries = [(n, f, p, None) for n, f, p in graphs]
    entries.extend((n, f, None, None) for n, f in files)
    for name, filename, point, git_path in [*entries, *git_files]:
        path = Path(filename)
        if path.is_symlink() or not path.is_file():
            raise ValueError('select regular local files only')
        with path.open('rb') as stream:
            raw = stream.read(remaining + 1)
        remaining -= len(raw)
        if remaining < 0:
            raise ValueError('input snapshot exceeds 64 MiB')
        if git_path is not None:
            body = read_file(json.loads(raw), point, os.fsencode(git_path))
        else:
            body = raw if point is None else read_projection(json.loads(raw), point)
        result.append((name, PinnedFile.from_bytes(point or hashlib.sha256(raw).hexdigest(), body)))
    return namespace(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mountpoint', type=Path)
    parser.add_argument('--graph', action='append', default=[], nargs=3,
                        metavar=('NAME', 'DOCUMENT', 'REVISION'))
    parser.add_argument('--git-file', action='append', default=[], nargs=4,
                        metavar=('NAME', 'CHANGE_IR', 'COMMIT', 'GIT_PATH'))
    parser.add_argument('--file', action='append', default=[], nargs=2, metavar=('NAME', 'SOURCE'))
    args = parser.parse_args()
    try:
        files = snapshot(args.graph, args.file, args.git_file)
        mount_readonly(args.mountpoint, files.items())
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
