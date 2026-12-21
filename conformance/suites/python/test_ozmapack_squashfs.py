import os
import shutil
import struct
import subprocess
import sys
import pytest
from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_backup import backup
from ozma_sdk.ozmapack_squashfs import export

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not all(map(shutil.which, ["mksquashfs", "unsquashfs"])),
    reason="Linux squashfs-tools required",
)


@pytest.mark.parametrize("sd", [False, True])
def test_embedded(tmp_path, sd):
    src = tmp_path / "src"
    src.mkdir()
    (src / "empty").mkdir()
    f = src / "app"
    f.write_bytes(b"abc" * 50000)
    f.chmod(0o755)
    os.link(f, src / "same")
    (src / "link").symlink_to("app")
    path = tmp_path / "pack"
    head = backup(src, path)["head"]
    img = tmp_path / "device"
    out = tmp_path / "out"
    opts = dict(expected=head, sd=sd, links=True, block_size=16384, alignment=65536)
    with Package.open(path) as p:
        for bad in [dict(expected="x"), dict(block_size=7777), dict(max_bytes=4095)]:
            with pytest.raises(ValueError):
                export(p, img, **(opts | bad))
            assert not img.exists()
        result = export(p, img, **opts)
        assert export(p, tmp_path / "again", **opts) == result
        with pytest.raises(FileExistsError):
            export(p, img, **opts)
    data = img.read_bytes()
    offset = result["offset"]
    assert len(data) % 65536 == 0 and data[offset : offset + 4] == b"hsqs"
    if sd:
        assert data[510:512] == b"\x55\xaa" and struct.unpack_from(
            "<II", data, 454
        ) == (2048, (len(data) - offset) // 512)
    subprocess.run(
        ["unsquashfs", "-processors", "1", "-offset", str(offset), "-d", out, img],
        check=True,
    )
    assert (out / "app").read_bytes() == f.read_bytes() and os.access(
        out / "app", os.X_OK
    )
    assert (
        (out / "empty").is_dir()
        and (out / "link").is_symlink()
        and os.path.samefile(out / "same", out / "app")
    )


def test_pack_image(tmp_path):
    img = tmp_path / "fs"
    out = tmp_path / "out"
    with Package.create(tmp_path / "data") as p:
        with p.workspace(expected=p.head) as w:
            w.put("key", b"old")
        old = p.head
        with p.workspace(expected=p.head) as w:
            w.put("key", b"new")
        head = p.head
        export(p, img, expected=head, layout="pack", compression="none")
    subprocess.run(["unsquashfs", "-processors", "1", "-d", out, img], check=True)
    with Package.open(out / "content.ozma") as p:
        assert p.verify(expected=head) and p.resolve("key", at=old).read(0, 3) == b"old"
