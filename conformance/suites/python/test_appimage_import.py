import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from ozma_sdk import Package
from ozma_sdk.ozmapack_appimage import RESOURCE, import_appimage
from ozma_sdk.ozmapack_compat import inspect


def fixture(tmp_path, entry):
    root = tmp_path / 'AppDir'
    root.mkdir()
    if entry == 'file':
        (root / 'AppRun').write_text('#!/bin/sh\nexit 99\n')
        (root / 'AppRun').chmod(0o755)
    elif entry == 'symlink':
        (root / 'AppRun').symlink_to('../../outside')
    fs = tmp_path / 'fs'
    subprocess.run(['mksquashfs', root, fs, '-quiet', '-no-progress', '-processors', '1'], check=True)
    stub = bytearray(128)
    stub[:11] = b'\x7fELF\x02\x01\x01\x00AI\x02'
    struct.pack_into('<HH', stub, 16, 3, 62)
    struct.pack_into('<Q', stub, 40, 64)
    struct.pack_into('<HH', stub, 58, 64, 1)
    if 'APPIMAGE_TEST_RUNTIME' in os.environ:
        stub = Path(os.environ['APPIMAGE_TEST_RUNTIME']).read_bytes()
    image = tmp_path / 'test.AppImage'
    image.write_bytes(stub + fs.read_bytes())
    return image


@pytest.mark.skipif(not all(shutil.which(t) for t in ('mksquashfs', 'unsquashfs')),
                    reason='needs squashfs-tools')
@pytest.mark.parametrize('entry', ['file', 'symlink', 'missing'])
def test_inventory(tmp_path, entry):
    image = fixture(tmp_path, entry)
    dest = tmp_path / 'result.pack'
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match='digest mismatch'):
        import_appimage(image, dest, sha256='0' * 64, architecture='x86_64')
    if entry == 'missing':
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            import_appimage(image, dest, sha256=digest, architecture='x86_64')
        assert not dest.exists()
        return
    with pytest.raises(ValueError, match='architecture mismatch'):
        import_appimage(image, dest, sha256=digest, architecture='aarch64')
    assert not dest.exists()
    result = import_appimage(image, dest, sha256=digest, architecture='x86_64')
    assert result['declarations']['app_run'] == entry
    assert result['grants'] == []
    with Package.open(dest) as pack:
        assert inspect(pack, result['generation'], 'appimage') == result
        with pack.resolve(RESOURCE).open() as f:
            assert f.read() == image.read_bytes()
    with pytest.raises(FileExistsError):
        import_appimage(image, dest, sha256=digest, architecture='x86_64')


def test_invalid_elf(tmp_path):
    image = tmp_path / 'bad'
    image.write_bytes(b'not ELF')
    with pytest.raises(ValueError, match='ELF64'):
        import_appimage(image, tmp_path / 'dest', sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
                        architecture='x86_64')
