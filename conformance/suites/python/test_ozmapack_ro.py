import os
import unittest
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk import Package
from ozma_sdk.ozmapack_ro import Image, export, key
from ozma_sdk.ozmafs import PinnedFile


class TestOzmaPackRO(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(TemporaryDirectory()))

    def test_incremental_extent_policy(self):
        data = b"a" * 4096 + b"tail"
        with Package.create(self.tmp_path / "p") as p:
            with p.workspace(expected=p.head) as w:
                w.put("old", data)
                w.put("kept", b"b" * 4096)
            point = p.head
            first = export(p, self.tmp_path / "first", expected=point, block_size=4096)
            with p.workspace(expected=point) as w:
                w.retire("old")
            opts = dict(expected=p.head, block_size=4096, codec="none", direct=["old"], alignment=8192)
            with Image(self.tmp_path / "first", pin=first["pin"]) as base:
                inc = export(p, self.tmp_path / "inc", base=base, **opts)
            full = export(p, self.tmp_path / "full", **opts)
            self.assertTrue(inc["pin"] == full["pin"])
            self.assertTrue((self.tmp_path / "inc").read_bytes() == (self.tmp_path / "full").read_bytes())
            with Image(self.tmp_path / "inc", pin=inc["pin"]) as image:
                old = image.resolve("old", at=point)
                self.assertTrue(old.read(0, len(data)) == data)
                for i, size in enumerate((4096, 4)):
                    off, n = old.direct_extent(i)
                    self.assertTrue(off % 8192 == 0 and n == size)
                self.assertTrue(image.resolve("kept").read(0, 4096) == b"b" * 4096)
                with self.assertRaises(KeyError):
                    image.resolve("old")

    def test_storage_options(self):
        store = {}
        blob = b"z" * 8192
        with Package.create(self.tmp_path / "p") as p:
            with p.workspace(expected=p.head) as w:
                w.put("program", blob)
                w.put("data", blob)
                w.put("small", b"abc")
                for i in range(60):
                    w.put("item:" + str(i), str(i).encode())
            opts = dict(block_size=4096, direct=["program"], alignment=8192)
            first = export(p, self.tmp_path / "first", expected=p.head, **opts)
            with Image(self.tmp_path / "first", pin=first["pin"]) as base:
                with p.workspace(expected=p.head) as w:
                    w.put("small", b"new")
                next_image = export(
                    p, self.tmp_path / "next", expected=p.head, base=base, **opts
                )
                self.assertTrue(next_image["reused_blocks"] and next_image["reused_pages"])
                self.assertTrue((
                    export(p, self.tmp_path / "full", expected=p.head, **opts)["pin"]
                    == next_image["pin"]
                ))
            info = export(
                p, self.tmp_path / "thin", expected=p.head, publish=store.__setitem__, **opts
            )
        with Image(
            self.tmp_path / "thin", pin=info["pin"], blocks=lambda h, n: store[h]
        ) as image:
            self.assertTrue(image.resolve("small").read(0, 3) == b"new")
            off, n = image.resolve("program").direct_extent(0)
            self.assertTrue(off % 8192 == 0 and n == 4096)
            self.assertTrue(image.resolve("data").open().read() == blob)
            store.update({k: b"x" * len(v) for k, v in store.items()})
            with self.assertRaises(ValueError):
                image.verify()

    def test_extra_codec_zstd(self):
        self._extra_codec("zstd", "zstandard")

    def test_extra_codec_lz4(self):
        self._extra_codec("lz4", "lz4.block")

    def _extra_codec(self, codec, module):
        try:
            import_module(module)
        except ImportError as exc:
            self.skipTest(f"cannot import {module}: {exc}")
        with Package.create(self.tmp_path / "p") as p:
            with p.workspace(expected=p.head) as w:
                w.put("data", b"hello" * 10000)
            info = export(p, self.tmp_path / "ro", expected=p.head, codec=codec)
        with Image(self.tmp_path / "ro", pin=info["pin"]) as image:
            self.assertTrue(image.resolve("data").open().read() == b"hello" * 10000)

    def test_native(self):
        path = self.tmp_path / "ro"
        data = os.urandom(4096) + b"a" * 9000
        with Package.create(self.tmp_path / "p") as p:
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
            self.assertTrue(export(p, self.tmp_path / "copy", **opts) == info)
            self.assertTrue(info["levels"] >= 3)
        (self.tmp_path / "p").unlink()
        raw = bytearray(path.read_bytes())
        calls = []

        def read(off, n):
            calls.append((off, n))
            return bytes(raw[off : off + n])

        source = PinnedFile("fixture", len(raw), read)
        with self.assertRaises(ValueError):
            Image(source, pin="0" * 64)
        calls.clear()
        with Image(source, pin=info["pin"]) as image:
            self.assertTrue(calls == [(0, 4096)])
            self.assertTrue(image.resolve("clone").read(4090, 20) == data[4090:4110])
            self.assertTrue(max(n for _, n in calls) <= 4096 and sum(n for _, n in calls) < len(raw))
            self.assertTrue(image.verify()["head"] == head and image.generation(1) == old)
            self.assertTrue(image.resolve("a", at=old).open().read() == data)
            self.assertTrue(image.resolve("a", "txt").open().read() == b"other")
            self.assertTrue(image.resolve("a").open().read() == b"changed")
            self.assertTrue(len(list(image.changes(1))) == 503 and len(list(image.changes(2))) == 3)
            self.assertTrue(list(image.relationships("a")) == [])
            self.assertTrue([
                r.resource_id for r in image.relationships("b", incoming=True, at=old)
            ] == ["edge"])
            with self.assertRaises(KeyError):
                image.resolve("edge")
            r = image.resolve("clone")
            a = image._lookup(key(b"D", r.rid, 1))
            self.assertTrue(a == image._lookup(key(b"D", image.resolve("a", at=old).rid, 1)))
            raw[a[0]] ^= 1
            self.assertTrue(r.read(0, 1) == data[:1])
            with self.assertRaises(ValueError):
                r.read(4096, 1)
            with self.assertRaises(ValueError):
                image.verify()
