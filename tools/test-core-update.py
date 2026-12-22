#!/usr/bin/env -S uv run --script
# /// script
# dependencies = ["tuf==7.0.1", "cryptography>=44"]
# ///
"""Independent Python TUF publisher and Rust offline staging regression."""
import hashlib
import fcntl
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from securesystemslib.signer import CryptoSigner
from tuf.api.metadata import (DelegatedRole, Delegations, Metadata, MetaFile, Root,
                              Snapshot, TargetFile, Targets, Timestamp)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from ozma_sdk import Package
from ozma_sdk.ozmapack_boot import export as boot
from ozma_sdk.ozmapack_ro import export as core


def sha(data):
    return hashlib.sha256(data).hexdigest()


def publish(repo, keys, version, files, expired=False, previous=None, root_version=1, shadow=False):
    md = repo / "metadata"
    objects = repo / "targets"
    md.mkdir(parents=True)
    objects.mkdir()
    expiry = datetime.now(timezone.utc) + timedelta(days=2)

    def sign(role, obj):
        obj.expires = expiry - timedelta(days=3) if expired and role == "timestamp" else expiry
        metadata = Metadata(obj)
        metadata.sign(keys[role])
        if role == "root" and previous:
            metadata.sign(previous, append=True)
        data = metadata.to_bytes()
        prefix = "" if role == "timestamp" else f"{obj.version}."
        (md / f"{prefix}{role}.json").write_bytes(data)
        return MetaFile.from_data(obj.version, data, ["sha256"])

    root = Root(consistent_snapshot=True, version=root_version)
    for role in root.roles:
        root.add_key(keys[role].public_key, role)
    sign("root", root)
    targets = Targets(version=version)
    key = keys["core"].public_key
    role = DelegatedRole("core", [key.keyid], 1, True, paths=["core.json", "block-*"])
    targets.delegations = Delegations({key.keyid: key}, {"core": role})
    delegated = Targets(version=version)
    for name, data in files.items():
        (objects / f"{sha(data)}.{name}").write_bytes(data)
        delegated.targets[name] = TargetFile.from_data(name, data, ["sha256"])
    if shadow:
        targets.targets["core.json"] = delegated.targets["core.json"]
    snapshot = Snapshot(version=version, meta={"core.json": sign("core", delegated),
                                               "targets.json": sign("targets", targets)})
    sign("timestamp", Timestamp(version=version, snapshot_meta=sign("snapshot", snapshot)))


def exercise(tmp, binary):
    files = {}
    (tmp / "state").mkdir()

    def artifact(name, pin):
        data = (tmp / name).read_bytes()
        hashes = []
        for i in range(0, len(data), 65536):
            block = data[i:i + 65536]
            files["block-" + sha(block)] = block
            hashes.append(sha(block))
        return dict(length=len(data), sha256=sha(data), pin=pin, blocks=hashes)

    with Package.create(tmp / "source") as package:
        with package.workspace(expected=package.head) as w:
            w.put("uki", b"fixture only" * 8000)
            w.put("init", b"fixture init")
        descriptor = dict(schema="org.ozma.core-pack/1", target="test", sequence=2,
                          rollback_index=2, generation=package.head,
                          boot=artifact("boot", boot(package, tmp / "boot", ["uki"])),
                          core=artifact("core", core(package, tmp / "core", expected=package.head)["pin"]))
    files["core.json"] = json.dumps(descriptor).encode()
    keys = {role: CryptoSigner.generate_ed25519() for role in Root().roles}
    keys["core"] = CryptoSigner.generate_ed25519()
    publish(tmp / "repo", keys, 2, files)
    anchor = tmp / "anchor"
    anchor.write_bytes((tmp / "repo/metadata/1.root.json").read_bytes())

    def run(dest, repo="repo", target="test", minimum=1, base=None, ok=False, reason=None):
        args = [binary, tmp / repo, anchor, tmp / "state", tmp / dest, target, str(minimum)]
        result = subprocess.run(args + ([tmp / base] if base else []), capture_output=True, text=True)
        assert (result.returncode == 0) == ok, (dest, result.stdout, result.stderr)
        if reason:
            assert reason in result.stderr, (dest, result.stderr)
        if not ok and dest != "A":
            assert not (tmp / dest / "core.json").exists()
        if ok:
            for name in ("boot", "core"):
                assert (tmp / dest / name).read_bytes() == (tmp / name).read_bytes()
        print(dest, result.stdout.strip() if ok else "denied")
        return result.stdout

    def recover(dest, ok):
        result = subprocess.run([binary, "recover", tmp / "state", tmp / dest],
                                capture_output=True, text=True)
        assert (result.returncode == 0) == ok, (dest, result.stderr)
        if ok:
            assert (tmp / dest / "core.json").read_bytes() == files["core.json"]
            assert not (tmp / dest / "pending.json").exists()

    run("A", ok=True)
    receipt_path, = (tmp / "state").glob("stage-*.json")
    checkpoint = json.loads(receipt_path.read_bytes())
    assert checkpoint["published"]
    checkpoint["published"] = False
    for before_rename in (True, False):
        receipt_path.write_text(json.dumps(checkpoint))
        if before_rename:
            (tmp / "A/core.json").rename(tmp / "A/pending.json")
        recover("A", True)
        assert json.loads(receipt_path.read_bytes())["published"]
    recover("A", True)
    if len(sys.argv) == 3:
        subprocess.run([sys.argv[2], tmp / "A"], check=True)
    run("A")
    with (tmp / "state/update.lock").open("r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run("busy", reason="update state busy")
    run("wrong", target="other")
    run("old", minimum=2)
    block = descriptor["boot"]["blocks"][1]
    obj = tmp / "repo/targets" / f"{block}.block-{block}"
    obj.write_bytes(b"corrupt")
    run("bad")
    recover("bad", False)
    obj.write_bytes(files["block-" + block])
    assert "reused_bytes=65536" in run("resumed", base="bad", ok=True)
    obj.write_bytes(b"corrupt")
    assert "reused_bytes=0" not in run("B", base="A", ok=True)
    (tmp / "B/core").write_bytes(b"damaged")
    recover("B", False)
    publish(tmp / "older", keys, 1, files)
    run("rollback", repo="older")
    publish(tmp / "expired", keys, 3, files, expired=True)
    run("stale", repo="expired")
    publish(tmp / "shadow", keys, 4, files, shadow=True)
    run("shadowed", repo="shadow", reason="shadowed descriptor")
    next_keys = {role: CryptoSigner.generate_ed25519() for role in keys}
    publish(tmp / "unsigned", next_keys, 5, files, root_version=2)
    run("invalid-rotation", repo="unsigned")
    publish(tmp / "signed", next_keys, 6, files, root_version=2, previous=keys["root"])
    run("rotated", repo="signed", ok=True)
    publish(tmp / "revoked", keys, 7, files)
    run("revoked", repo="revoked")
    files["core.json"] += b" "
    publish(tmp / "conflict", next_keys, 8, files, root_version=2)
    run("substitution", repo="conflict", reason="staged sequence conflict")
    descriptor["sequence"] = 3
    descriptor["generation"] = "00" * 32
    files["core.json"] = json.dumps(descriptor).encode()
    publish(tmp / "mixed", next_keys, 9, files, root_version=2)
    run("mismatch", repo="mixed", reason="mixed boot generation")
    receipt, = (tmp / "state").glob("offer-*.json")
    assert json.loads(receipt.read_bytes())["descriptor_sha256"] == sha((tmp / "A/core.json").read_bytes())
    files["core.json"] = json.dumps(dict(descriptor, generation=json.loads((tmp / "A/core.json").read_bytes())["generation"])).encode()
    publish(tmp / "new", next_keys, 10, files, root_version=2)
    run("C", repo="new", ok=True)
    recover("A", False)
    recover("C", True)
    (tmp / "state/root.json").unlink()
    run("missing-root", repo="signed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        exercise(Path(directory), Path(sys.argv[1]).resolve())
