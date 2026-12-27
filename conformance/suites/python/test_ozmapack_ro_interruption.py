# SPDX-License-Identifier: MIT
import hashlib
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_ro as ro


class PublicationInterruption(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.dest = root / "output" / "image"
        self.dest.parent.mkdir()
        self.store = root / "blocks"
        self.store.mkdir()
        self.pack = p = self.enterContext(Package.create(root / "pack"))
        self.old, self.new = b"a" * 4096, b"b" * 4096
        with p.workspace(expected=p.head) as w:
            w.put("data", self.old)
        self.point = p.head
        ancestor = {}
        path = root / "base"
        info = ro.export(p, path, expected=self.point, publish=ancestor.__setitem__)
        self.base = self.enterContext(
            ro.Image(path, pin=info["pin"], blocks=lambda key, size: ancestor[key])
        )
        self.assertEqual(self.base.verify()["head"], self.point)
        with p.workspace(expected=self.point) as w:
            w.put("data", self.new)
        self.expected = {}
        self.full = root / "full"
        full = ro.export(p, self.full, expected=p.head, publish=self.expected.__setitem__)
        self.pin = full["pin"]
        self.assertEqual(
            self.expected, {hashlib.sha256(b).hexdigest(): b for b in (self.old, self.new)}
        )

    def export(self):
        def publish(key, data):
            (self.store / key).write_bytes(data)

        ro.export(self.pack, self.dest, expected=self.pack.head, base=self.base, publish=publish)

    def check_publication(self):
        self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])
        self.assertEqual({f.name: f.read_bytes() for f in self.store.iterdir()}, self.expected)

    def test_existing_destination_after_publish(self):
        self.dest.write_bytes(b"keep")
        before = self.dest.stat()
        with self.assertRaises(FileExistsError):
            self.export()
        self.check_publication()
        self.assertTrue(os.path.samestat(before, self.dest.stat()))
        self.assertEqual(self.dest.read_bytes(), b"keep")

    def test_verify_after_link_error_without_retry(self):
        def link_then_error(src, dst):
            os.link(src, dst)
            raise OSError("after link")

        with patch.object(ro, "os", wraps=os) as local_os:
            local_os.link.side_effect = link_then_error
            with self.assertRaisesRegex(OSError, "after link"):
                self.export()
            local_os.link.assert_called_once()
        self.check_publication()
        self.assertEqual(self.dest.read_bytes(), self.full.read_bytes())

        def blocks(key, size):
            return (self.store / key).read_bytes()

        with ro.Image(self.dest, pin=self.pin, blocks=blocks) as image:
            self.assertEqual(image.verify()["head"], self.pack.head)
            self.assertEqual(image.resolve("data", at=self.point).read(0, 4096), self.old)
            self.assertEqual(image.resolve("data").read(0, 4096), self.new)


if __name__ == "__main__":
    unittest.main()
