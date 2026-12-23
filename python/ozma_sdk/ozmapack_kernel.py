# SPDX-License-Identifier: MIT
"""Development-only, immutable Linux kernel generations in OzmaPack.

This format records artifact identity and integrity; it does not establish
hardware compatibility, signature trust, security, or qualification.
"""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath

from .ozmapack import Package, _json, _require

SCHEMA = "org.ozma.kernel-generation/1"
RESOURCE = "kernel:generation"
FILES = {
    "release": "release",
    "config": "config",
    "bzImage": "bzImage",
    "ozma.ko": "ozma.ko",
    "uapi": "uapi.h",
}
QUIC = {"quic.ko", "tls_helper", "quic_uapi"}
NATIVE = {
    "attachment",
    "mapping_loader",
    "reliable_uapi",
    "carrier_uapi",
    "reliable_source",
    "probe_module",
}
OPS = {"ops_loader", "ops_standard", "ops_compact"}
OPTIONAL = {name: name for name in QUIC | NATIVE | OPS}
MODULE_TRAILER = b"~Module signature appended~\n"


def _safe(name):
    _require(
        type(name) is str
        and name
        and not PurePosixPath(name).is_absolute()
        and "\\" not in name
        and all(x not in ("", ".", "..") for x in name.split("/")),
        "unsafe kernel resource path",
    )
    return name


def _read_file(path):
    path = Path(path)
    _require(path.is_file() and not path.is_symlink(), "expected regular input file")
    return path.read_bytes()


def _validate_inputs(tag, commit):
    _require(
        type(tag) is str and re.fullmatch(r"next-[0-9]{8}", tag),
        "invalid pinned next tag",
    )
    _require(
        type(commit) is str
        and len(commit) == 40
        and all(c in "0123456789abcdef" for c in commit),
        "invalid pinned commit",
    )


def _validate_public_bytes(name, blob):
    lowered = blob.lower()
    _require(
        not re.search(rb"-----begin [^\n-]*private key-----", lowered),
        "private key material is not allowed",
    )
    if name == "signer_cert":
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import Encoding

        if blob.startswith(b"-----BEGIN CERTIFICATE-----"):
            cert = x509.load_pem_x509_certificate(blob)
            _require(
                blob.strip() == cert.public_bytes(Encoding.PEM).strip(),
                "expected one public certificate",
            )
        else:
            cert = x509.load_der_x509_certificate(blob)
            _require(
                blob == cert.public_bytes(Encoding.DER),
                "expected one public certificate",
            )


def _validate_module(name, blob):
    _require(
        blob.endswith(MODULE_TRAILER),
        f"{name} is missing Linux module signature trailer",
    )


def capture(pack, *, tag, commit, paths, signer_cert=None):
    """Capture supplied artifact paths as a new immutable generation.

    ``paths`` requires release, config, bzImage, ozma.ko and uapi. Optional
    quic.ko, quic_uapi and tls_helper must be supplied together. Supply only
    public artifacts. Screening PEM markers cannot detect arbitrary secrets.
    """
    _validate_inputs(tag, commit)
    _require(
        type(paths) is dict and set(FILES) <= set(paths) <= set(FILES) | set(OPTIONAL),
        "invalid kernel inputs",
    )
    has_quic = "quic.ko" in paths or "tls_helper" in paths or "quic_uapi" in paths
    _require(
        not has_quic or {"quic.ko", "tls_helper", "quic_uapi"} <= set(paths),
        "quic module, TLS helper and UAPI must be paired",
    )
    data = {key: _read_file(path) for key, path in paths.items()}
    _require(
        not OPS.intersection(data) or OPS | NATIVE <= data.keys(),
        "incomplete struct_ops bundle",
    )
    _require(
        not NATIVE.intersection(data) or NATIVE <= data.keys(),
        "incomplete native attachment",
    )
    _validate_module("ozma.ko", data["ozma.ko"])
    if "probe_module" in data:
        _validate_module("probe_module", data["probe_module"])
    if has_quic:
        _validate_module("quic.ko", data["quic.ko"])
    for key, blob in data.items():
        _validate_public_bytes(key, blob)
    if signer_cert is not None:
        data["signer_cert"] = _read_file(signer_cert)
        _validate_public_bytes("signer_cert", data["signer_cert"])
    base = pack.head
    files = {
        key: {
            "resource": "kernel:" + key,
            "size": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
        }
        for key, blob in sorted(data.items())
    }
    manifest = {
        "schema": SCHEMA,
        "status": "development-only",
        "qualification": "none",
        "tag": tag,
        "commit": commit,
        "files": files,
        "base_head": base,
    }
    with pack.workspace(
        expected=base, evidence={"purpose": "development-only kernel generation"}
    ) as w:
        for key, blob in data.items():
            w.put(
                "kernel:" + key,
                blob,
                kind="org.ozma.kernel-artifact/1",
                metadata={"name": key},
            )
        w.put(
            RESOURCE,
            _json(manifest).encode(),
            kind=SCHEMA,
            metadata={"manifest": manifest},
        )
    return {**manifest, "head": pack.head}


def verify(pack, *, tag, commit, head, at=None):
    """Independently check head binding, exact pin, resource set and all digests."""
    _validate_inputs(tag, commit)
    _require(type(head) is str and len(head) == 64, "independent --head is required")
    pack.verify(expected=head)
    point = pack.head if at is None else at
    _require(pack.head == point, "kernel verification requires current pack head")
    entry = pack.resolve(RESOURCE, at=point)
    _require(entry.kind == SCHEMA, "invalid kernel manifest resource")
    manifest = json.loads(entry.read(0, entry.size))
    _require(
        _json(manifest).encode() == entry.read(0, entry.size),
        "noncanonical kernel manifest",
    )
    _require(
        manifest.get("schema") == SCHEMA
        and manifest.get("status") == "development-only"
        and manifest.get("qualification") == "none",
        "invalid development-only status",
    )
    _require(
        manifest.get("tag") == tag and manifest.get("commit") == commit,
        "kernel identity mismatch",
    )
    _require(
        manifest.get("base_head")
        in {row[0] for row in pack.db.execute("SELECT hash FROM generations")}
        and pack._seq(manifest["base_head"]) + 1 == pack._seq(point),
        "kernel manifest head binding mismatch",
    )
    files = manifest.get("files")
    _require(
        type(files) is dict and set(FILES) <= set(files),
        "missing required kernel artifacts",
    )
    names = set(files)
    _require(
        not OPS.intersection(names) or OPS | NATIVE <= names,
        "incomplete struct_ops bundle",
    )
    _require(
        not NATIVE.intersection(names) or NATIVE <= names,
        "incomplete native attachment",
    )
    _require(
        names <= set(FILES) | set(OPTIONAL) | {"signer_cert"}
        and (("quic.ko" in names) == ("tls_helper" in names) == ("quic_uapi" in names)),
        "invalid kernel artifact set",
    )
    blobs = {}
    for key, info in files.items():
        _require(
            type(info) is dict and set(info) == {"resource", "size", "sha256"},
            "invalid artifact record",
        )
        resource_id = "kernel:" + key
        _require(info["resource"] == resource_id, "artifact resource identity mismatch")
        resource = pack.resolve(resource_id, at=point)
        _require(
            resource.kind == "org.ozma.kernel-artifact/1"
            and resource.metadata.get("name") == key,
            "invalid kernel artifact",
        )
        blob = resource.read(0, resource.size)
        _require(
            info["size"] == len(blob)
            and info["sha256"] == hashlib.sha256(blob).hexdigest(),
            "kernel artifact digest mismatch",
        )
        _validate_public_bytes(key, blob)
        if key in {"ozma.ko", "quic.ko", "probe_module"}:
            _validate_module(key, blob)
        blobs[key] = blob
    actual = {
        r.resource_id
        for r in pack.resources(at=point)
        if r.resource_id.startswith("kernel:") and r.resource_id != RESOURCE
    }
    _require(
        actual == {v["resource"] for v in files.values()},
        "unexpected kernel resource set",
    )
    return manifest, blobs


def stage(pack, destination, *, tag, commit, head, at=None):
    """Verify and extract all artifacts into a new private directory."""
    _, blobs = verify(pack, tag=tag, commit=commit, head=head, at=at)
    destination = Path(destination)
    _require(not destination.exists(), "kernel destination already exists")
    destination.mkdir(mode=0o700, parents=False)
    try:
        for name, blob in blobs.items():
            filename = name if name != "signer_cert" else "signer.cert"
            target = destination / _safe(filename)
            fd = os.open(
                target,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
            with os.fdopen(fd, "wb") as stream:
                stream.write(blob)
                stream.flush()
                os.fsync(stream.fileno())
        (destination / "STATUS.txt").write_text(
            "DEVELOPMENT ONLY; NOT QUALIFIED\n", encoding="ascii"
        )
    except BaseException:
        import shutil

        shutil.rmtree(destination)
        raise
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser(
        "capture", help="capture artifact files into a new package generation"
    )
    c.add_argument("package")
    c.add_argument("--tag", required=True)
    c.add_argument("--commit", required=True)
    c.add_argument("--release", required=True)
    c.add_argument("--config", required=True)
    c.add_argument("--bzimage", required=True)
    c.add_argument("--ozma-ko", required=True)
    c.add_argument("--uapi", required=True)
    c.add_argument("--quic-ko")
    c.add_argument("--tls-helper")
    c.add_argument("--quic-uapi")
    for name in sorted(NATIVE | OPS):
        c.add_argument("--" + name.replace("_", "-"))
    c.add_argument("--signer-cert")
    v = sub.add_parser(
        "verify", help="verify pinned identity and every artifact digest"
    )
    v.add_argument("package")
    v.add_argument("--tag", required=True)
    v.add_argument("--commit", required=True)
    v.add_argument("--head", required=True)
    s = sub.add_parser("stage", help="verify and extract into a fresh directory")
    s.add_argument("package")
    s.add_argument("destination")
    s.add_argument("--tag", required=True)
    s.add_argument("--commit", required=True)
    s.add_argument("--head", required=True)
    args = parser.parse_args(argv)
    if args.command == "capture":
        paths = {
            k: getattr(
                args,
                {"bzImage": "bzimage", "ozma.ko": "ozma_ko", "uapi": "uapi"}.get(k, k),
            )
            for k in FILES
        }
        paths.update(
            {
                k: getattr(args, k.replace(".", "_").replace("-", "_"))
                for k in OPTIONAL
                if getattr(args, k.replace(".", "_").replace("-", "_"))
            }
        )
        package = Path(args.package)
        opener = (
            Package.open(package, writable=True)
            if package.exists()
            else Package.create(package)
        )
        with opener as pack:
            result = capture(
                pack,
                tag=args.tag,
                commit=args.commit,
                paths=paths,
                signer_cert=args.signer_cert,
            )
    else:
        with Package.open(args.package) as pack:
            if args.command == "verify":
                result = verify(pack, tag=args.tag, commit=args.commit, head=args.head)[
                    0
                ]
            else:
                result = {
                    "staged": str(
                        stage(
                            pack,
                            args.destination,
                            tag=args.tag,
                            commit=args.commit,
                            head=args.head,
                        )
                    ),
                    "status": "development-only",
                }
    print(_json(result))


if __name__ == "__main__":
    main()
