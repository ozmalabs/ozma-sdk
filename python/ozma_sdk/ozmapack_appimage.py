# SPDX-License-Identifier: MIT
"""Offline, byte-preserving Type 2 AppImage inventory. Never execute the runtime."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from .ozmapack import Package

ARCHES = {62: 'x86_64', 183: 'aarch64'}
MAX_BYTES = 8 * 1024**3
RESOURCE = 'compat:appimage'


def _inspect_file(path, generation):
    size = path.stat().st_size
    with path.open('rb') as f:
        header = f.read(64)
        if (len(header) != 64 or header[:7] != b'\x7fELF\x02\x01\x01'
                or header[8:11] != b'AI\x02'):
            raise ValueError('expected little-endian ELF64 Type 2 AppImage')
        kind, machine = struct.unpack_from('<HH', header, 16)
        table, = struct.unpack_from('<Q', header, 40)
        stride, count = struct.unpack_from('<HH', header, 58)
        offset = table + stride * count
        if (kind not in (2, 3) or machine not in ARCHES or table < 64 or stride != 64
                or not count or offset + 96 > size):
            raise ValueError('unsupported AppImage ELF layout')
        f.seek(offset)
        sb = f.read(96)
        used, = struct.unpack_from('<Q', sb, 40)
        if sb[:4] != b'hsqs' or not 96 <= used <= size - offset:
            raise ValueError('invalid embedded SquashFS')
        f.seek(0)
        digest = hashlib.sha256()
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
    # Only list the fixed root entry. A symlink is recorded but never followed.
    listing = subprocess.check_output(
        ['unsquashfs', '-strict-errors', '-processors', '1', '-lln', '-no-wildcards',
         '-offset', str(offset), str(path.resolve()), 'AppRun'],
        stdin=subprocess.DEVNULL, timeout=30, env={'PATH': os.environ['PATH'], 'LC_ALL': 'C'})
    rows = listing.splitlines()
    if len(rows) != 2 or not re.fullmatch(
            rb'(?:-[rwx-]{9} +[^\n]+ squashfs-root/AppRun|l[rwx-]{9} +[^\n]+ squashfs-root/AppRun -> .+)',
            rows[1]):
        raise ValueError('expected AppRun file or symlink')
    return dict(schema='org.ozma.compat-inventory/1', ecosystem='appimage',
                source_name='sha256:' + digest.hexdigest(), generation=generation,
                declarations=dict(architecture=ARCHES[machine], format='type2',
                                  size=size, squashfs_offset=offset,
                                  app_run='symlink' if rows[1].startswith(b'l') else 'file'),
                disposition='inventory-only', grants=[])


def _resource(pack, expected):
    if not expected:
        raise ValueError('missing generation')
    pack.verify(expected=expected)
    resource = pack.resolve(RESOURCE, at=expected)
    if resource.kind != 'org.ozma.appimage/1' or not 0 < resource.size <= MAX_BYTES:
        raise ValueError('invalid AppImage resource')
    return resource


def stage_guest_image(pack, destination, *, generation, sha256, architecture, max_bytes):
    """Publish a non-executable copy for a separately authorized disposable guest."""
    if not re.fullmatch('[a-f0-9]{64}', sha256) or architecture not in ARCHES.values():
        raise ValueError('invalid guest pins')
    resource = _resource(pack, generation)
    if resource.size > max_bytes:
        raise ValueError('guest image budget exceeded')
    with tempfile.TemporaryDirectory(dir=Path(destination).parent) as tmp:
        path = Path(tmp) / 'image'
        resource.restore(path)
        path.chmod(0o600)
        with path.open('rb') as stream:
            digest = hashlib.sha256()
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() != sha256:
            raise ValueError('guest digest mismatch')
        info = _inspect_file(path, generation)['declarations']
        if info['architecture'] != architecture or info['app_run'] != 'file':
            raise ValueError('unsupported guest entry or architecture')
        os.link(path, destination)
        return info


def inspect_appimage(pack, expected):
    resource = _resource(pack, expected)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'image'
        resource.restore(path)
        return _inspect_file(path, expected)


def import_appimage(source, destination, *, sha256, architecture):
    if not re.fullmatch('[a-f0-9]{64}', sha256) or architecture not in ARCHES.values():
        raise ValueError('invalid AppImage approval')
    dest = Path(destination)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / 'snapshot'
        image = Path(tmp) / 'image'
        digest = hashlib.sha256()
        with Path(source).open('rb') as src, image.open('xb') as out:
            while chunk := src.read(1024 * 1024):
                if out.tell() + len(chunk) > MAX_BYTES:
                    raise ValueError('AppImage too large')
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != sha256:
            raise ValueError('AppImage digest mismatch')
        with Package.create(stage) as pack:
            with pack.workspace(expected=pack.head) as w, image.open('rb') as f:
                w.put(RESOURCE, f, kind='org.ozma.appimage/1')
            report = inspect_appimage(pack, pack.head)
            if (report['source_name'] != 'sha256:' + sha256
                    or report['declarations']['architecture'] != architecture):
                raise ValueError('AppImage identity or architecture mismatch')
        os.link(stage, dest)
        return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--architecture', required=True, choices=ARCHES.values())
    print(json.dumps(import_appimage(**vars(parser.parse_args())), sort_keys=True))
