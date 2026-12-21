import os
import pytest
from ozma_sdk import Package
from ozma_sdk.ozmapack_ro import Image, export, key
from ozma_sdk.ozmafs import PinnedFile


def test_native(tmp_path):
    path = tmp_path / "ro"
    data = os.urandom(4096) + b"a" * 9000
    with Package.create(tmp_path / "p") as p:
        with p.workspace(expected=p.head, evidence={"note": "test"}) as w:
            w.put("a", data)
            w.put("a", b"other", rep="txt")
            w.relate("edge", "a", "uses", "b")
            for i in range(500):
                w.put(str(i), b"")
        old = p.head
        with p.workspace(expected=p.head) as w:
            w.clone("clone", p.resolve("a"))
            w.retire("edge")
            w.put("a", b"changed")
        head = p.head
        opts = dict(expected=head, block_size=4096)
        info = export(p, path, **opts)
        assert export(p, tmp_path / "copy", **opts) == info
        assert info["levels"] >= 3
    (tmp_path / "p").unlink()
    raw = bytearray(path.read_bytes())
    calls = []

    def read(off, n):
        calls.append((off, n))
        return bytes(raw[off : off + n])

    source = PinnedFile("fixture", len(raw), read)
    with pytest.raises(ValueError):
        Image(source, pin="0" * 64)
    calls.clear()
    with Image(source, pin=info["pin"]) as image:
        assert calls == [(0, 4096)]
        assert image.resolve("clone").read(4090, 20) == data[4090:4110]
        assert max(n for _, n in calls) <= 4096 and sum(n for _, n in calls) < len(raw)
        assert image.verify()["head"] == head and image.generation(1) == old
        assert image.resolve("a", at=old).open().read() == data
        assert image.resolve("a", "txt").open().read() == b"other"
        assert image.resolve("a").open().read() == b"changed"
        assert len(list(image.changes(1))) == 503 and len(list(image.changes(2))) == 3
        assert list(image.relationships("a")) == []
        assert [
            r.resource_id for r in image.relationships("b", incoming=True, at=old)
        ] == ["edge"]
        with pytest.raises(KeyError):
            image.resolve("edge")
        r = image.resolve("clone")
        a = image._lookup(key(b"D", r.rid, 1))
        assert a == image._lookup(key(b"D", image.resolve("a", at=old).rid, 1))
        raw[a[0]] ^= 1
        assert r.read(0, 1) == data[:1]
        with pytest.raises(ValueError):
            r.read(4096, 1)
        with pytest.raises(ValueError):
            image.verify()
