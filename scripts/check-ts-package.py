# SPDX-License-Identifier: MIT
"""Verify the actual npm pack archive from the typescript directory.

The package version is the SDK snapshot version in ../VERSION. When the
v<VERSION> tag exists, the packaged sources must equal that tag's sources, so
the version names exactly the snapshot the bindings were generated from.
"""
import json
from pathlib import Path
import subprocess
import sys
import tarfile

# Inputs that determine the published bindings.
BINDING_INPUTS = (':(top)typescript/src', ':(top,glob)spec/proto/**/*.proto', ':(top)buf.gen.yaml',
                  ':(top)typescript/tsconfig.json')
# Compared without `version`, which names the snapshot, and `files`, whose
# effect verify() checks directly. Dependency, export or lock changes count.
MANIFESTS = ('typescript/package.json', 'typescript/package-lock.json')


def git(*args):
    return subprocess.run(['git', *args], capture_output=True, text=True)


def manifest(rev, path):
    data = json.loads(subprocess.check_output(['git', 'show', f'{rev}:{path}'], cwd=git_root()))
    data.pop('version', None)
    data.pop('files', None)
    data.get('packages', {}).get('', {}).pop('version', None)
    return data


def git_root():
    return git('rev-parse', '--show-toplevel').stdout.strip()


def check_provenance(package):
    version = Path('../VERSION').read_text().strip()
    if package['version'] != version:
        raise ValueError(f'package version {package["version"]} is not SDK VERSION {version}')
    tag = f'v{version}'
    # Without history and tags a missing v<VERSION> tag is indistinguishable
    # from an unreleased snapshot, so the comparison would be skipped silently.
    if git('rev-parse', '--is-shallow-repository').stdout.strip() != 'false':
        raise ValueError('provenance check needs a full clone (fetch-depth: 0)')
    if not git('tag', '--list', 'v[0-9]*').stdout.strip():
        raise ValueError('no release tags fetched; cannot establish provenance')
    if git('rev-parse', '--verify', '--quiet', f'refs/tags/{tag}').returncode:
        return  # Snapshot being prepared; the tag check runs when it is pushed.
    changed = git('diff', '--name-only', tag, 'HEAD', '--', *BINDING_INPUTS)
    if changed.returncode:
        raise ValueError(f'cannot compare with {tag}: {changed.stderr.strip()}')
    paths = changed.stdout.split()
    paths += [path for path in MANIFESTS if manifest(tag, path) != manifest('HEAD', path)]
    if paths:
        raise ValueError(f'bindings differ from {tag}; advance VERSION:\n' + '\n'.join(paths))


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
        # Sources are compared with the commit, not the working tree, so a
        # local edit cannot be packed under a committed identity.
        wanted = (subprocess.check_output(['git', 'show', f'HEAD:./{path}'])
                  if path in sources else Path(path).read_bytes())
        if archive.extractfile('package/' + path).read() != wanted:
            raise ValueError(f'packaged bytes differ: {path}')
    package = json.loads(Path('package.json').read_text())
    lock = json.loads(Path('package-lock.json').read_text())
    for entry in (lock, lock['packages']['']):
        if any(entry[key] != package[key] for key in ('name', 'version')):
            raise ValueError('package/lock identity mismatch')
    check_provenance(package)


if __name__ == '__main__':
    with tarfile.open(sys.argv[1]) as archive:
        verify(archive)
