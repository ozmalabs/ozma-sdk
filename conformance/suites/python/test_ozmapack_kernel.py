import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_kernel import MODULE_TRAILER, capture, main, stage, verify

TAG = "next-20261223"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def fixture_files(root, optional=False):
    names = {
        "release": b"6.1.0-next",
        "config": b"CONFIG_TEST=y\n",
        "bzImage": b"kernel-image",
        "ozma.ko": b"signed-module" + MODULE_TRAILER,
        "uapi": b"#define OZMA_API 1\n",
    }
    if optional:
        names.update(
            {
                "quic.ko": b"signed-quic" + MODULE_TRAILER,
                "tls_helper": b"tls-helper",
                "quic_uapi": b"#define QUIC_API 1\n",
            }
        )
    paths = {}
    for name, data in names.items():
        path = root / name
        path.write_bytes(data)
        paths[name] = path
    cert = root / "signer.cert"
    if optional:
        from cryptography import x509
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding

        key = Ed25519PrivateKey.generate()
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")])
        now = datetime.now(UTC)
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .serial_number(1)
            .public_key(key.public_key())
            .not_valid_before(now)
            .not_valid_after(now + timedelta(days=1))
            .sign(key, None)
        )
        cert.write_bytes(certificate.public_bytes(Encoding.PEM))
    return paths, cert


def test_capture_verify_and_stage(tmp_path):
    paths, cert = fixture_files(tmp_path, optional=True)
    pack_path = tmp_path / "kernel.ozma"
    with Package.create(pack_path) as pack:
        report = capture(pack, tag=TAG, commit=COMMIT, paths=paths, signer_cert=cert)
        manifest, blobs = verify(pack, tag=TAG, commit=COMMIT, head=report["head"])
        assert manifest["status"] == "development-only"
        assert manifest["qualification"] == "none"
        assert report["head"] == pack.head
        assert all(
            manifest["files"][key]["sha256"] == hashlib.sha256(blob).hexdigest()
            for key, blob in blobs.items()
        )
        dest = stage(
            pack, tmp_path / "fresh", tag=TAG, commit=COMMIT, head=report["head"]
        )
        assert (dest / "ozma.ko").read_bytes() == b"signed-module" + MODULE_TRAILER
        assert b"BEGIN CERTIFICATE" in (dest / "signer.cert").read_bytes()
        assert "NOT QUALIFIED" in (dest / "STATUS.txt").read_text()
        with pytest.raises(ValueError, match="already exists"):
            stage(pack, dest, tag=TAG, commit=COMMIT, head=report["head"])
        with pytest.raises(ValueError, match="identity"):
            verify(pack, tag=TAG, commit="f" * 40, head=report["head"])


def test_rejects_unpaired_optional_and_bad_pin(tmp_path):
    paths, _ = fixture_files(tmp_path)
    paths["quic.ko"] = paths["ozma.ko"]
    with Package.create(tmp_path / "bad.ozma") as pack:
        with pytest.raises(ValueError, match="paired"):
            capture(pack, tag=TAG, commit=COMMIT, paths=paths)
        del paths["quic.ko"]
        with pytest.raises(ValueError, match="commit"):
            capture(pack, tag=TAG, commit="not-a-commit", paths=paths)


def test_detects_artifact_digest_corruption(tmp_path):
    paths, _ = fixture_files(tmp_path)
    with Package.create(tmp_path / "kernel.ozma") as pack:
        capture(pack, tag=TAG, commit=COMMIT, paths=paths)
        base = pack.head
        with pack.workspace(expected=base) as w:
            w.put(
                "kernel:ozma.ko",
                b"changed",
                kind="org.ozma.kernel-artifact/1",
                metadata={"name": "ozma.ko"},
            )
        with pytest.raises(ValueError):
            verify(pack, tag=TAG, commit=COMMIT, head=base)


def test_cli_creates_package_and_requires_independent_head(tmp_path):
    paths, _ = fixture_files(tmp_path)
    package = tmp_path / "cli.ozma"
    main(
        [
            "capture",
            str(package),
            "--tag",
            TAG,
            "--commit",
            COMMIT,
            "--release",
            str(paths["release"]),
            "--config",
            str(paths["config"]),
            "--bzimage",
            str(paths["bzImage"]),
            "--ozma-ko",
            str(paths["ozma.ko"]),
            "--uapi",
            str(paths["uapi"]),
        ]
    )
    with Package.open(package) as pack:
        head = pack.head
    with pytest.raises(SystemExit):
        main(["verify", str(package), "--tag", TAG, "--commit", COMMIT])
    main(["verify", str(package), "--tag", TAG, "--commit", COMMIT, "--head", head])


def test_rejects_private_key_and_invalid_tag(tmp_path):
    paths, _ = fixture_files(tmp_path)
    paths["config"].write_bytes(b"-----BEGIN PRIVATE KEY-----\nsecret")
    with Package.create(tmp_path / "bad-key.ozma") as pack:
        with pytest.raises(ValueError, match="private key"):
            capture(pack, tag=TAG, commit=COMMIT, paths=paths)
        paths["config"].write_bytes(b"config")
        with pytest.raises(ValueError, match="tag"):
            capture(pack, tag="next-1.2.3", commit=COMMIT, paths=paths)
        paths["ozma.ko"].write_bytes(b"unsigned")
        with pytest.raises(ValueError, match="signature trailer"):
            capture(pack, tag=TAG, commit=COMMIT, paths=paths)


def test_rejects_extra_data_after_certificate(tmp_path):
    paths, cert = fixture_files(tmp_path, optional=True)
    cert.write_bytes(cert.read_bytes() + b"other bytes")
    with Package.create(tmp_path / "cert.pack") as pack, pytest.raises(ValueError):
        capture(pack, tag=TAG, commit=COMMIT, paths=paths, signer_cert=cert)


def test_native_bundle_is_indivisible(tmp_path):
    paths, _ = fixture_files(tmp_path)
    with Package.create(tmp_path / "native.pack") as pack:
        paths["attachment"] = paths["bzImage"]
        with pytest.raises(ValueError, match="incomplete native"):
            capture(pack, tag=TAG, commit=COMMIT, paths=paths)
        for name in (
            "reliable_uapi",
            "carrier_uapi",
            "mapping_loader",
            "reliable_source",
        ):
            paths[name] = paths["uapi"]
        paths["probe_module"] = paths["ozma.ko"]
        paths["ops_loader"] = paths["uapi"]
        with pytest.raises(ValueError, match="incomplete struct_ops"):
            capture(pack, tag=TAG, commit=COMMIT, paths=paths)
        paths["ops_standard"] = paths["ops_compact"] = paths["uapi"]
        head = capture(pack, tag=TAG, commit=COMMIT, paths=paths)["head"]
        _, blobs = verify(pack, tag=TAG, commit=COMMIT, head=head)
        assert set(blobs) == set(paths)
