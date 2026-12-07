# SPDX-License-Identifier: MIT
"""Verify the actual npm pack archive from the typescript directory."""
import json
from pathlib import Path
import subprocess
import sys
import tarfile


def verify(archive):
    sources = subprocess.check_output(['git', 'ls-files', 'src'], text=True).splitlines()
    expected = {'package.json', 'README.md', 'LICENSE', *sources}
    for source in sources:
        stem = source.removeprefix('src/').removesuffix('.ts')
        for suffix in ('.js', '.js.map', '.d.ts', '.d.ts.map'):
            expected.add(f'dist/{stem}{suffix}')
    members = archive.getmembers()
    if (len(members) != len(expected) or not all(m.isfile() for m in members)
            or {m.name for m in members} != {'package/' + p for p in expected}):
        raise ValueError('unexpected or missing package files')
    for path in expected:
        if archive.extractfile('package/' + path).read() != Path(path).read_bytes():
            raise ValueError(f'packaged bytes differ: {path}')
    package = json.loads(Path('package.json').read_text())
    lock = json.loads(Path('package-lock.json').read_text())
    for entry in (lock, lock['packages']['']):
        if any(entry[key] != package[key] for key in ('name', 'version')):
            raise ValueError('package/lock identity mismatch')


if __name__ == '__main__':
    with tarfile.open(sys.argv[1]) as archive:
        verify(archive)
