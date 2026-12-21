import os
import pytest
from ozma_sdk import Package
from ozma_sdk.ozmapack_ro import Image, export, key
from ozma_sdk.ozmafs import PinnedFile


def test_storage_options(tmp_path):
    store = {}
    blob = b"z" * 8192
    with Package.create(tmp_path / "p") as p:
        with p.workspace(expected=p.head) as w:
            w.put("program", blob)
            w.put("data", blob)
            w.put("small", b"abc")
            for i in range(60):
                w.put("item:" + str(i), str(i).encode())
        opts = dict(block_size=4096, direct=["program"], alignment=8192)
        first = export(p, tmp_path / "first", expected=p.head, **opts)
        with Image(tmp_path / "first", pin=first["pin"]) as base:
            with p.workspace(expected=p.head) as w:
                w.put("small", b"new")
            next_image = export(
                p, tmp_path / "next", expected=p.head, base=base, **opts
            )
            assert next_image["reused_blocks"] and next_image["reused_pages"]
            assert (
                export(p, tmp_path / "full", expected=p.head, **opts)["pin"]
                == next_image["pin"]
            )
        info = export(
            p, tmp_path / "thin", expected=p.head, publish=store.__setitem__, **opts
        )
    with Image(
        tmp_path / "thin", pin=info["pin"], blocks=lambda h, n: store[h]
    ) as image:
        assert image.resolve("small").read(0, 3) == b"new"
        off, n = image.resolve("program").direct_extent(0)
        assert off % 8192 == 0 and n == 4096
        assert image.resolve("data").open().read() == blob
        store.update({k: b"x" * len(v) for k, v in store.items()})
        with pytest.raises(ValueError):
            image.verify()


@pytest.mark.parametrize("codec,module", [("zstd", "zstandard"), ("lz4", "lz4.block")])
def test_extra_codec(tmp_path, codec, module):
    pytest.importorskip(module)
    with Package.create(tmp_path / "p") as p:
        with p.workspace(expected=p.head) as w:
            w.put("data", b"hello" * 10000)
        info = export(p, tmp_path / "ro", expected=p.head, codec=codec)
    with Image(tmp_path / "ro", pin=info["pin"]) as image:
        assert image.resolve("data").open().read() == b"hello" * 10000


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
