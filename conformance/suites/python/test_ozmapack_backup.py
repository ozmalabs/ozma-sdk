import io
import os
import shutil
import sys
import pytest
from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_backup import backup, recover, send, receive

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="Linux directory publication"
)


def test_backup_transfer(tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    (root / "empty").mkdir()
    (root / ".git").mkdir()
    data = os.urandom(320000)
    f = root / "file"
    f.write_bytes(data)
    f.chmod(0o751)
    stamp = f.stat().st_mtime_ns
    os.link(f, root / "alias")
    (root / "pointer").symlink_to("file")
    (root / "zero").touch()
    image = tmp_path / "backup"
    head = backup(root, image, alignment=4096)["head"]
    shutil.rmtree(root)
    stream = io.BytesIO()
    with Package.open(image) as p:
        send(p, stream, expected=head)
    image.unlink()
    raw = stream.getvalue()
    dst = tmp_path / "received"
    for pin, limit in [(head, len(raw) - 1), ("0" * 64, len(raw))]:
        with pytest.raises(ValueError):
            receive(io.BytesIO(raw), dst, expected=pin, max_bytes=limit)
        assert not dst.exists()
    receive(io.BytesIO(raw), dst, expected=head, max_bytes=len(raw))
    with pytest.raises(ValueError):
        receive(
            io.BytesIO(raw + b"!"),
            tmp_path / "extra",
            expected=head,
            max_bytes=len(raw) + 1,
        )
    with Package.open(dst) as p:
        assert recover(p, root, expected=head)["inert_links"] == 1
        assert (
            (root / "empty").is_dir()
            and (root / ".git").is_dir()
            and (root / "zero").stat().st_size == 0
        )
        assert (
            f.read_bytes() == data
            and f.stat().st_mtime_ns == stamp
            and f.stat().st_mode & 0o777 == 0o751
        )
        assert (
            not os.path.samefile(f, root / "alias")
            and (root / "pointer").read_bytes() == b"file"
        )
        second = tmp_path / "second"
        recover(p, second, expected=head, links=True, hardlinks=True)
        assert (
            os.path.samefile(second / "file", second / "alias")
            and (second / "pointer").is_symlink()
        )
        with pytest.raises(FileExistsError):
            recover(p, root, expected=head)


def test_unsafe_links(tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    (root / "link").symlink_to("../outside")
    with pytest.raises(ValueError):
        backup(root, root / "loop")
    path = tmp_path / "image"
    head = backup(root, path)["head"]
    with Package.open(path) as p:
        with pytest.raises(ValueError):
            recover(p, tmp_path / "bad", expected=head, links=True)
        assert not (tmp_path / "bad").exists()
    os.mkfifo(root / "pipe")
    with pytest.raises(ValueError):
        backup(root, tmp_path / "fifo")
    assert not (tmp_path / "fifo").exists()
