import pytest

from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_runtime import capture, stage, verify


def test_signed_capture_verify_stage(tmp_path):
    crypto = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    from cryptography.hazmat.primitives import serialization

    key = crypto.Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    root = tmp_path / "root"
    root.mkdir()
    (root / "bin").mkdir()
    (root / "bin" / "app").write_bytes(b"trusted runtime")
    (root / "bin" / "app").chmod(0o755)
    (root / 'data').write_bytes(b'x' * (8 * 1024**2))
    p = tmp_path / "runtime.ozma"
    with Package.create(p) as pack:
        manifest = capture(pack, root, version="1.2", profile="minimal", arch="x86_64", private_key=key)
        assert manifest["head"] != pack.head
        with pytest.raises(ValueError, match="identity"):
            verify(pack, public_key=public, version="wrong")
        assert verify(pack, public_key=public, version="1.2", profile="minimal", arch="x86_64")[0] == manifest
        dest = stage(pack, tmp_path / "staged", public_key=public)
        assert (dest / "bin" / "app").read_bytes() == b"trusted runtime"
        assert (dest / 'data').stat().st_size == 8 * 1024**2
        with pytest.raises(ValueError, match='signature'):
            verify(pack, public_key=crypto.Ed25519PrivateKey.generate().public_key())
        assert (dest / "bin" / "app").stat().st_mode & 0o777 == 0o755
        with pytest.raises(ValueError, match="already exists"):
            stage(pack, dest, public_key=public)


def test_capture_rejects_symlink(tmp_path):
    crypto = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to("missing")
    with Package.create(tmp_path / "p.ozma") as pack:
        with pytest.raises(ValueError, match="symlink or special"):
            capture(pack, root, version="1", profile="p", arch="a", private_key=crypto.Ed25519PrivateKey.generate())
