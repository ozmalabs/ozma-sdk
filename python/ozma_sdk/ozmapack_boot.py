# SPDX-License-Identifier: MIT
"""Read-only boot projection: fixed-size sorted pages and aligned byte ranges."""

import hashlib
import os
import struct
import tempfile
from pathlib import Path

PAGE = 4096
ENTRY = struct.Struct("<128sQQ32s32s48x")
HEADER = struct.Struct("<8sIIQ32s32s")


def export(pack, path, keys, *, at=None, max_logical_bytes=None):
    """Export one point. Optionally cap the sum of selected logical sizes.

    Each name counts in full, including shared or sparse content. The inclusive
    limit excludes directory pages and padding. None keeps the unlimited default.
    """
    point = pack.head if at is None else at
    path = Path(path)
    names = sorted(keys)
    if not 1 <= len(names) <= 65536 or len(set(names)) != len(names):
        raise ValueError("invalid boot selection")

    def selected(name):
        if len(name.encode()) >= 128:
            raise ValueError("boot key exceeds slot")
        r = pack.resolve(name, at=point)
        if r.kind in ("org.ozma.link/1", "org.ozma.frame/1"):
            raise ValueError("boot projection requires local untransformed bytes")
        return r

    if max_logical_bytes is not None:
        if type(max_logical_bytes) is not int or max_logical_bytes < 0:
            raise ValueError("max_logical_bytes must be a nonnegative integer")
        remaining = max_logical_bytes
        # Retain only revision IDs, not every resource's decoded metadata.
        revisions = []
        for name in names:
            r = selected(name)
            if r.size > remaining:
                raise ValueError("OzmaPack logical byte budget exceeded")
            remaining -= r.size
            revisions.append(r.revision)

    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "image"
        with staged.open("x+b") as dst:
            start = PAGE + ((len(names) + 15) // 16) * PAGE
            catalog = hashlib.sha256()
            for i, name in enumerate(names):
                r = selected(name)
                if max_logical_bytes is not None and r.revision != revisions[i]:
                    raise ValueError("boot selection changed")
                digest = hashlib.sha256()
                dst.seek(start)
                with r.open() as src:
                    while data := src.read(65536):
                        digest.update(data)
                        dst.write(data)
                entry = ENTRY.pack(
                    name.encode(),
                    start,
                    r.size,
                    bytes.fromhex(r.revision),
                    digest.digest(),
                )
                dst.seek(PAGE + i * ENTRY.size)
                dst.write(entry)
                catalog.update(entry)
                start += ((r.size + PAGE - 1) // PAGE) * PAGE
            dst.truncate(start)
            header = HEADER.pack(
                b"OZBOOT01", 1, PAGE, len(names), bytes.fromhex(point), catalog.digest()
            )
            dst.seek(0)
            dst.write(header)
            dst.flush()
            os.fsync(dst.fileno())
        os.chmod(staged, 0o600)
        os.link(staged, path)
    return hashlib.sha256(header).hexdigest()
