# SPDX-License-Identifier: MIT
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ozma_sdk import Package, ozmapack_ro as ro
from ozma_sdk.ozmapack import Resource


class TestROBudget(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(TemporaryDirectory(prefix="ro-budget-")))

    def rejected(self, pack, dest, limit, match="logical byte budget exceeded", **opts):
        def unexpected(*args, **kwargs):
            self.fail("budget refusal must precede verification, reads, staging and publication")

        with ExitStack() as stack:
            stack.enter_context(patch.object(pack, "verify", unexpected))
            stack.enter_context(patch.object(pack, "_block", unexpected))
            stack.enter_context(patch.object(Resource, "read", unexpected))
            stack.enter_context(patch.object(ro.tempfile, "TemporaryDirectory", unexpected))
            stack.enter_context(patch.object(Path, "open", unexpected))
            with self.assertRaisesRegex(ValueError, match):
                ro.export(pack, dest, expected=pack.head, max_logical_bytes=limit,
                          publish=unexpected, **opts)
        self.assertTrue(not dest.exists() and not pack.db.in_transaction)

    def test_invalid_budget_negative(self):
        self._invalid_budget(-1)

    def test_invalid_budget_true(self):
        self._invalid_budget(True)

    def test_invalid_budget_false(self):
        self._invalid_budget(False)

    def test_invalid_budget_float(self):
        self._invalid_budget(0.0)

    def test_invalid_budget_string(self):
        self._invalid_budget('3')

    def _invalid_budget(self, bad):
        with Package.create(self.tmp_path / "p") as p:
            self.rejected(p, self.tmp_path / "out", bad, "max_logical_bytes")

    def test_empty_and_tiny(self):
        with Package.create(self.tmp_path / "p") as p:
            with p.workspace(expected=p.head) as w:
                w.put("empty", b"")
            old = p.head
            ro.export(p, self.tmp_path / "zero", expected=old, max_logical_bytes=0)
            with p.workspace(expected=p.head) as w:
                w.put("tiny", b"abc", layout="paged")
            for limit in (0, 2):
                self.rejected(p, self.tmp_path / "out", limit)
            info = ro.export(p, self.tmp_path / "out", expected=p.head, max_logical_bytes=3)
            with ro.Image(self.tmp_path / "out", pin=info["pin"]) as img:
                self.assertTrue(img.resolve("tiny").read(0, 3) == b"abc")
            with self.assertRaisesRegex(ValueError, "unexpected head"):
                ro.export(p, self.tmp_path / "stale", expected=old, max_logical_bytes=3)

    def test_history_bindings_and_reuse_compact(self):
        self._history_bindings_and_reuse(None)

    def test_history_bindings_and_reuse_aligned(self):
        self._history_bindings_and_reuse(4096)

    def _history_bindings_and_reuse(self, alignment):
        with Package.create(self.tmp_path / "p", alignment=alignment) as p:
            with p.workspace(expected=p.head) as w:
                first = w.put("a", b"A" * 40)
            original = p.head
            base = ro.export(p, self.tmp_path / "base", expected=original)
            with p.workspace(expected=p.head) as w:
                w.clone("b", p.resolve("a"))
                w.clone("a", p.resolve("a"), rep="alt")
                w.put("a", b"new")
            middle = p.head
            with p.workspace(expected=p.head) as w:
                w.retire("b")
                self.assertTrue(w.put("a", b"A" * 40) == first)
            # Three different bindings share one 40-byte root; A -> new -> A
            # repeats a revision. Retired b and superseded new are still exported.
            opts = dict(expected=p.head, direct=["a"])
            with ro.Image(self.tmp_path / "base", pin=base["pin"]) as old:
                self.rejected(p, self.tmp_path / "out", 122, base=old, direct=["a"])
                info = ro.export(p, self.tmp_path / "out", max_logical_bytes=123, base=old, **opts)
            plain = ro.export(p, self.tmp_path / "plain", **opts)
            self.assertTrue(plain["pin"] == info["pin"])
            self.assertTrue((self.tmp_path / "plain").read_bytes() == (self.tmp_path / "out").read_bytes())
            with ro.Image(self.tmp_path / "out", pin=info["pin"]) as img:
                self.assertTrue(img.resolve("a", at=middle).read(0, 3) == b"new")
                self.assertTrue(img.resolve("b", at=middle).read(0, 40) == b"A" * 40)
                self.assertTrue(img.resolve("a", "alt").read(0, 40) == b"A" * 40)
                self.assertTrue(img.resolve("a").read(0, 40) == b"A" * 40)
                with self.assertRaises(KeyError):
                    img.resolve("b")

    def test_repeated_subtree(self):
        with Package.create(self.tmp_path / "p") as p:
            with p.workspace(expected=p.head) as w:
                # Eight references to one branch, itself eight references to one leaf.
                leaf = w._store(b"x")
                branch = w._store(None, [leaf] * 8)
                root, size = w._store(None, [branch] * 8)
                w._revision("shared", "native", "bytes", "{}", (root, size, 2))
            self.assertTrue(p.verify()["blocks"] == 3 and size == 64)
            self.rejected(p, self.tmp_path / "out", 63)
            pool = {}
            info = ro.export(p, self.tmp_path / "out", expected=p.head, publish=pool.__setitem__,
                             max_logical_bytes=64)
            self.assertTrue(list(pool.values()) == [b"x" * 64])
            with ro.Image(self.tmp_path / "out", pin=info["pin"], blocks=lambda h, n: pool[h]) as img:
                self.assertTrue(img.resolve("shared").read(0, 64) == b"x" * 64)

    def test_sparse_history_rejected_before_expansion_compact(self):
        self._sparse_history_rejected_before_expansion(None)

    def test_sparse_history_rejected_before_expansion_aligned(self):
        self._sparse_history_rejected_before_expansion(4096)

    def _sparse_history_rejected_before_expansion(self, alignment):
        with Package.create(self.tmp_path / 'p', alignment=alignment) as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put('disk', b'')
            with p.workspace(expected=p.head) as w:
                rev = w.truncate('disk', 1 << 40, layout='paged', expected=rev)
            with p.workspace(expected=p.head) as w:
                w.truncate('disk', 1, layout='paged', expected=rev)
            # The current byte plus the historical TiB exceed a one-TiB budget.
            self.rejected(p, self.tmp_path / 'out', 1 << 40)

    def test_append_charges_both_revisions(self):
        with Package.create(self.tmp_path / "p") as p:
            with p.workspace(expected=p.head) as w:
                rev = w.put("index", b"a" * 4096, layout="paged")
            old = p.head
            with p.workspace(expected=old) as w:
                w.append("index", b"!", layout="paged", expected=rev)
            self.rejected(p, self.tmp_path / "out", 8192)
            info = ro.export(p, self.tmp_path / "out", expected=p.head, max_logical_bytes=8193)
            with ro.Image(self.tmp_path / "out", pin=info["pin"]) as img:
                prior = img.resolve("index", at=old)
                self.assertTrue(prior.size == 4096 and prior.read(4095, 1) == b"a")
                self.assertTrue(img.resolve("index").read(4095, 2) == b"a!")
