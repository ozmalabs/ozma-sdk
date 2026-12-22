# SPDX-License-Identifier: MIT
"""Signed, operator-trusted runtime bundles for OzmaPack.

The operator supplies the Ed25519 public key out of band. A manifest signature
is not a trust-on-first-use mechanism and does not authorize arbitrary code.
"""

import argparse
import base64
import hashlib
import os
import stat
from pathlib import Path, PurePosixPath

from .ozmapack import _json, _require

SCHEMA = "org.ozma.runtime/1"
RESOURCE = "runtime:bundle"
MAX_FILES = 4096
MAX_FILE = 256 * 1024 * 1024
MAX_TOTAL = 1024 * 1024 * 1024
CHUNK = 65536


def _safe_name(name):
    _require(type(name) is str and name and len(name.encode()) <= 4096, "invalid runtime path")
    p = PurePosixPath(name)
    _require(not p.is_absolute() and "\\" not in name and all(x not in ("", ".", "..") for x in name.split("/")), "unsafe runtime path")
    return name


def _crypto():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    except ImportError as exc:
        raise RuntimeError("runtime signatures require the cryptography library") from exc
    return serialization, Ed25519PrivateKey, Ed25519PublicKey


def capture(pack, source, *, version, profile, arch, private_key, paths=None):
    """Capture trusted regular files and publish payload + signature atomically.

    ``private_key`` is an Ed25519PrivateKey or 32-byte raw private key. ``paths``
    selects paths relative to source; omitted captures the complete tree.
    Returns the canonical signed manifest dictionary.
    """
    serialization, Private, _ = _crypto()
    key = Private.from_private_bytes(private_key) if isinstance(private_key, bytes) else private_key
    _require(isinstance(key, Private), "expected Ed25519 private key")
    for value in (version, profile, arch):
        _require(type(value) is str and value and len(value.encode()) <= 256, "invalid runtime identity")
    _require(not Path(source).is_symlink() and Path(source).is_dir(), 'expected a runtime directory')
    root = Path(source).resolve(strict=True)
    selected = sorted(_safe_name(n) for n in paths) if paths is not None else None
    files = {}
    total = 0
    candidates = selected if selected is not None else sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_symlink() or not p.is_dir()
    )
    _require(len(candidates) <= MAX_FILES, "too many runtime entries")
    for name in candidates:
        path = root / _safe_name(name)
        _require(path.parent.resolve(strict=True) == path.parent, 'symlink in runtime path')
        _require(name not in files, 'duplicate runtime path')
        st = path.lstat()
        _require(stat.S_ISREG(st.st_mode), "runtime contains symlink or special file")
        _require(st.st_size <= MAX_FILE and total + st.st_size <= MAX_TOTAL, "runtime exceeds size limit")
        digest = hashlib.sha256()
        with path.open("rb") as f:
            while data := f.read(CHUNK):
                digest.update(data)
        files[name] = {"sha256": digest.hexdigest(), "size": st.st_size, "mode": 0o755 if st.st_mode & 0o111 else 0o644}
        total += st.st_size
    _require(files, "empty runtime")
    payload = bytearray()
    for name, info in files.items():
        path = root / name
        _require(stat.S_ISREG(path.lstat().st_mode), "runtime changed during capture")
        data = path.read_bytes()
        _require(len(data) == info["size"] and hashlib.sha256(data).hexdigest() == info["sha256"], "runtime changed during capture")
        payload.extend(len(name.encode()).to_bytes(4, "big")); payload.extend(name.encode())
        payload.extend(info["mode"].to_bytes(4, "big")); payload.extend(len(data).to_bytes(8, "big")); payload.extend(data)
    digest = hashlib.sha256(payload).hexdigest()
    # Generation IDs include changes, whose revisions include this metadata.
    # Use a two-step reservation: the signed body binds to the exact pre-capture
    # head and is verified against that immutable snapshot (not the new head).
    manifest = {"schema": SCHEMA, "version": version, "profile": profile, "arch": arch,
                "head": pack.head, "files": files, "payload_sha256": digest, "payload_size": len(payload)}
    signed = _json(manifest).encode()
    signature = key.sign(signed)
    with pack.workspace(expected=manifest['head']) as w:
        w.put(RESOURCE, bytes(payload), kind=SCHEMA, metadata={"manifest": manifest,
              "signature": base64.b64encode(signature).decode(),
              "public_key": base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()})
    return manifest


def verify(pack, *, public_key, version=None, profile=None, arch=None, at=None):
    """Verify manifest against operator-pinned raw 32-byte key or public-key object."""
    _, _, Public = _crypto()
    key = Public.from_public_bytes(public_key) if isinstance(public_key, bytes) else public_key
    _require(isinstance(key, Public), "expected Ed25519 public key")
    point = pack.head if at is None else at
    resource = pack.resolve(RESOURCE, at=point)
    _require(resource.kind == SCHEMA, "unsupported runtime schema")
    meta = resource.metadata
    manifest = meta.get("manifest")
    _require(type(manifest) is dict and manifest.get("schema") == SCHEMA, "invalid runtime manifest")
    expected = {"version": version, "profile": profile, "arch": arch}
    for k, v in expected.items():
        _require(v is None or manifest.get(k) == v, "runtime identity mismatch")
    _require(manifest.get("head") in {g[0] for g in pack.db.execute("SELECT hash FROM generations")} and
             pack._seq(manifest.get("head")) <= pack._seq(point), "runtime manifest has invalid pack-head binding")
    try:
        key.verify(base64.b64decode(meta["signature"], validate=True), _json(manifest).encode())
    except Exception as exc:
        raise ValueError("invalid runtime signature") from exc
    _require(resource.size == manifest.get('payload_size') and 0 < resource.size <= MAX_TOTAL + MAX_FILES * 4112,
             'runtime payload exceeds limits')
    aperture = 8 * 1024**2
    payload = b''.join(resource.read(offset, min(aperture, resource.size - offset))
                       for offset in range(0, resource.size, aperture))
    _require(len(payload) == manifest.get("payload_size") and hashlib.sha256(payload).hexdigest() == manifest.get("payload_sha256"), "runtime payload digest mismatch")
    return manifest, payload


def stage(pack, destination, *, public_key, version=None, profile=None, arch=None, at=None):
    """Verify then safely extract into a fresh private directory; never overwrite."""
    manifest, payload = verify(pack, public_key=public_key, version=version, profile=profile, arch=arch, at=at)
    destination = Path(destination)
    _require(not destination.exists(), "runtime destination already exists")
    destination.mkdir(mode=0o700, parents=False)
    try:
        pos = 0
        seen = set()
        entries = manifest["files"]
        _require(type(entries) is dict and 0 < len(entries) <= MAX_FILES, "invalid runtime files")
        for _ in range(len(entries)):
            _require(pos + 4 <= len(payload), "truncated runtime payload")
            n = int.from_bytes(payload[pos:pos+4], "big"); pos += 4
            _require(0 < n <= 4096 and pos + n + 12 <= len(payload), "invalid runtime entry")
            name = _safe_name(payload[pos:pos+n].decode("utf-8")); pos += n
            mode = int.from_bytes(payload[pos:pos+4], "big"); pos += 4
            size = int.from_bytes(payload[pos:pos+8], "big"); pos += 8
            _require(name not in seen and name in entries and mode in (0o644, 0o755) and size <= MAX_FILE and pos + size <= len(payload), "invalid runtime entry")
            data = payload[pos:pos+size]; pos += size; seen.add(name)
            info = entries[name]
            _require(info == {"sha256": hashlib.sha256(data).hexdigest(), "size": size, "mode": mode}, "runtime file mismatch")
            target = destination.joinpath(*name.split("/"))
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _require(not target.exists(), "duplicate runtime path")
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(data); f.flush(); os.fsync(f.fileno())
            os.chmod(target, mode)
        _require(pos == len(payload) and seen == set(entries), "invalid runtime payload")
    except BaseException:
        # Only the fresh, private destination created above is removed.
        import shutil
        shutil.rmtree(destination)
        raise
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("verify"); p.add_argument("pack"); p.add_argument("--public-key", required=True); p.add_argument("--version"); p.add_argument("--profile"); p.add_argument("--arch")
    args = parser.parse_args(argv)
    from .ozmapack import Package
    key = Path(args.public_key).read_bytes()
    _require(len(key) == 32, "public key file must contain raw 32-byte Ed25519 key")
    with Package.open(args.pack) as pack:
        manifest, _ = verify(pack, public_key=key, version=args.version, profile=args.profile, arch=args.arch)
        print(_json(manifest))


if __name__ == "__main__":
    main()
