import pytest
from ozma_sdk.widget_archive import DocumentStore
from ozma_sdk.widget_sync import apply, export

MODEL = {"type": "document", "revision": 1, "paragraphs": [[{"text": "hello"}]]}


def bases(store, ids):
    return {ident: store.load(ident) for ident in ids}


def test_incremental_update_replay_and_atomic_conflict(tmp_path):
    from ozma_sdk.widget_sync import _hash

    with (
        DocumentStore(tmp_path / "left", "p", "app") as src,
        DocumentStore(tmp_path / "right", "p", "app") as dst,
    ):
        for db in (src, dst):
            db.save("a", MODEL, 0)
        base = dst.load("a")
        src.save("a", dict(MODEL, revision=2, paragraphs=[[{"text": "update"}]]), 1)
        path = tmp_path / "delta"
        pin = export(src, path, bases={"a": base}, authorize=True)
        args = {
            "pin": pin,
            "authorize": True,
            "expected_bases": {"a": {"version": 1, "hash": _hash(base["model"])}},
            "conflict_dir": tmp_path / "conflicts",
        }
        for _ in range(2):
            assert apply(dst, path, **args) == 1
        assert dst.load("a") == src.load("a")
        for db in (src, dst):
            db.save("b", MODEL, 0)
        prior = bases(dst, ["a", "b"])
        src.save("a", dict(MODEL, revision=3), 2)
        src.save("b", dict(MODEL, revision=2), 1)
        dst.save("b", dict(MODEL, revision=4), 1)
        path = tmp_path / "batch"
        args["pin"] = export(src, path, bases=prior, authorize=True)
        args["expected_bases"] = {
            k: {"version": v["version"], "hash": _hash(v["model"])}
            for k, v in prior.items()
        }
        for _ in range(2):
            with pytest.raises(ValueError, match="conflict"):
                apply(dst, path, **args)
        assert dst.load("a") == prior["a"] and dst.load("b")["model"]["revision"] == 4


def test_offline_two_way_and_replay(tmp_path):
    ids = ["a", "b"]
    with (
        DocumentStore(tmp_path / "a.db", "p", "app") as left,
        DocumentStore(tmp_path / "b.db", "p", "app") as right,
    ):
        left.save("a", MODEL, 0)
        pin = export(
            left, tmp_path / "first.ozpk", bases=bases(right, ids), authorize=True
        )
        assert (
            apply(
                right,
                tmp_path / "first.ozpk",
                pin=pin,
                expected_bases={i: {"version": 0, "hash": None} for i in ["a"]},
                conflict_dir=tmp_path / "conflicts",
                authorize=True,
            )
            == 1
        )
        assert right.load("a") == left.load("a")
        right.save("b", dict(MODEL, paragraphs=[[{"text": "peer"}]]), 0)
        pin2 = export(right, tmp_path / "back.ozpk", bases={"b": None}, authorize=True)
        assert (
            apply(
                left,
                tmp_path / "back.ozpk",
                pin=pin2,
                expected_bases={"b": {"version": 0, "hash": None}},
                conflict_dir=tmp_path / "conflicts",
                authorize=True,
            )
            == 1
        )
        assert left.load("b") == right.load("b")
        assert (
            apply(
                right,
                tmp_path / "first.ozpk",
                pin=pin,
                expected_bases={"a": {"version": 0, "hash": None}},
                conflict_dir=tmp_path / "conflicts",
                authorize=True,
            )
            == 1
        )


def test_conflict_preserves_pack_and_local_data(tmp_path):
    with (
        DocumentStore(tmp_path / "src", "p", "app") as src,
        DocumentStore(tmp_path / "dst", "p", "app") as dst,
    ):
        src.save("doc", MODEL, 0)
        pack = tmp_path / "exchange"
        pin = export(src, pack, bases={"doc": None}, authorize=True)
        dst.save("doc", dict(MODEL, revision=2), 0)
        with pytest.raises(ValueError, match="conflict"):
            apply(
                dst,
                pack,
                pin=pin,
                expected_bases={"doc": {"version": 0, "hash": None}},
                conflict_dir=tmp_path / "private-conflicts",
                authorize=True,
            )
        assert dst.load("doc")["model"]["revision"] == 2
        files = list((tmp_path / "private-conflicts").iterdir())
        assert len(files) == 1 and files[0].read_bytes() == pack.read_bytes()


def test_tamper_rejected(tmp_path):
    with (
        DocumentStore(tmp_path / "src", "p", "app") as src,
        DocumentStore(tmp_path / "dst", "p", "app") as dst,
    ):
        src.save("doc", MODEL, 0)
        path = tmp_path / "pack"
        pin = export(src, path, bases={"doc": None}, authorize=True)
        path.write_bytes(path.read_bytes()[:-1] + bytes([path.read_bytes()[-1] ^ 1]))
        with pytest.raises(ValueError):
            apply(
                dst,
                path,
                pin=pin,
                expected_bases={"doc": {"version": 0, "hash": None}},
                conflict_dir=tmp_path / "conflicts",
                authorize=True,
            )
        assert dst.load("doc") is None
