# SPDX-License-Identifier: MIT
from pathlib import Path

import pytest
from ozma_sdk import Package, ozmapack_ro as ro
from ozma_sdk.ozmapack import Resource


def rejected(pack, dest, limit, monkeypatch, match="logical byte budget exceeded", **opts):
    def unexpected(*args, **kwargs):
        pytest.fail("budget refusal must precede verification, reads, staging and publication")

    with monkeypatch.context() as m:
        m.setattr(pack, "verify", unexpected)
        m.setattr(pack, "_block", unexpected)
        m.setattr(Resource, "read", unexpected)
        m.setattr(ro.tempfile, "TemporaryDirectory", unexpected)
        m.setattr(Path, "open", unexpected)
        with pytest.raises(ValueError, match=match):
            ro.export(pack, dest, expected=pack.head, max_logical_bytes=limit,
                      publish=unexpected, **opts)
    assert not dest.exists() and not pack.db.in_transaction


@pytest.mark.parametrize("bad", [-1, True, False, 0.0, "3"])
def test_invalid_budget(tmp_path, monkeypatch, bad):
    with Package.create(tmp_path / "p") as p:
        rejected(p, tmp_path / "out", bad, monkeypatch, "max_logical_bytes")


def test_empty_and_tiny(tmp_path, monkeypatch):
    with Package.create(tmp_path / "p") as p:
        with p.workspace(expected=p.head) as w:
            w.put("empty", b"")
        old = p.head
        ro.export(p, tmp_path / "zero", expected=old, max_logical_bytes=0)
        with p.workspace(expected=p.head) as w:
            w.put("tiny", b"abc", layout="paged")
        for limit in (0, 2):
            rejected(p, tmp_path / "out", limit, monkeypatch)
        info = ro.export(p, tmp_path / "out", expected=p.head, max_logical_bytes=3)
        with ro.Image(tmp_path / "out", pin=info["pin"]) as img:
            assert img.resolve("tiny").read(0, 3) == b"abc"
        with pytest.raises(ValueError, match="unexpected head"):
            ro.export(p, tmp_path / "stale", expected=old, max_logical_bytes=3)


@pytest.mark.parametrize("alignment", [None, 4096])
def test_history_bindings_and_reuse(tmp_path, monkeypatch, alignment):
    with Package.create(tmp_path / "p", alignment=alignment) as p:
        with p.workspace(expected=p.head) as w:
            first = w.put("a", b"A" * 40)
        original = p.head
        base = ro.export(p, tmp_path / "base", expected=original)
        with p.workspace(expected=p.head) as w:
            w.clone("b", p.resolve("a"))
            w.clone("a", p.resolve("a"), rep="alt")
            w.put("a", b"new")
        middle = p.head
        with p.workspace(expected=p.head) as w:
            w.retire("b")
            assert w.put("a", b"A" * 40) == first
        # Three different bindings share one 40-byte root; A -> new -> A
        # repeats a revision. Retired b and superseded new are still exported.
        opts = dict(expected=p.head, direct=["a"])
        with ro.Image(tmp_path / "base", pin=base["pin"]) as old:
            rejected(p, tmp_path / "out", 122, monkeypatch, base=old, direct=["a"])
            info = ro.export(p, tmp_path / "out", max_logical_bytes=123, base=old, **opts)
        plain = ro.export(p, tmp_path / "plain", **opts)
        assert plain["pin"] == info["pin"]
        assert (tmp_path / "plain").read_bytes() == (tmp_path / "out").read_bytes()
        with ro.Image(tmp_path / "out", pin=info["pin"]) as img:
            assert img.resolve("a", at=middle).read(0, 3) == b"new"
            assert img.resolve("b", at=middle).read(0, 40) == b"A" * 40
            assert img.resolve("a", "alt").read(0, 40) == b"A" * 40
            assert img.resolve("a").read(0, 40) == b"A" * 40
            with pytest.raises(KeyError):
                img.resolve("b")


def test_repeated_subtree(tmp_path, monkeypatch):
    with Package.create(tmp_path / "p") as p:
        with p.workspace(expected=p.head) as w:
            # Eight references to one branch, itself eight references to one leaf.
            leaf = w._store(b"x")
            branch = w._store(None, [leaf] * 8)
            root, size = w._store(None, [branch] * 8)
            w._revision("shared", "native", "bytes", "{}", (root, size, 2))
        assert p.verify()["blocks"] == 3 and size == 64
        rejected(p, tmp_path / "out", 63, monkeypatch)
        pool = {}
        info = ro.export(p, tmp_path / "out", expected=p.head, publish=pool.__setitem__,
                         max_logical_bytes=64)
        assert list(pool.values()) == [b"x" * 64]
        with ro.Image(tmp_path / "out", pin=info["pin"], blocks=lambda h, n: pool[h]) as img:
            assert img.resolve("shared").read(0, 64) == b"x" * 64


@pytest.mark.parametrize('alignment', [None, 4096])
def test_sparse_history_rejected_before_expansion(tmp_path, monkeypatch, alignment):
    with Package.create(tmp_path / 'p', alignment=alignment) as p:
        with p.workspace(expected=p.head) as w:
            rev = w.put('disk', b'')
        with p.workspace(expected=p.head) as w:
            rev = w.truncate('disk', 1 << 40, layout='paged', expected=rev)
        with p.workspace(expected=p.head) as w:
            w.truncate('disk', 1, layout='paged', expected=rev)
        # The current byte plus the historical TiB exceed a one-TiB budget.
        rejected(p, tmp_path / 'out', 1 << 40, monkeypatch)


def test_append_charges_both_revisions(tmp_path, monkeypatch):
    with Package.create(tmp_path / "p") as p:
        with p.workspace(expected=p.head) as w:
            rev = w.put("index", b"a" * 4096, layout="paged")
        old = p.head
        with p.workspace(expected=old) as w:
            w.append("index", b"!", layout="paged", expected=rev)
        rejected(p, tmp_path / "out", 8192, monkeypatch)
        info = ro.export(p, tmp_path / "out", expected=p.head, max_logical_bytes=8193)
        with ro.Image(tmp_path / "out", pin=info["pin"]) as img:
            prior = img.resolve("index", at=old)
            assert prior.size == 4096 and prior.read(4095, 1) == b"a"
            assert img.resolve("index").read(4095, 2) == b"a!"
