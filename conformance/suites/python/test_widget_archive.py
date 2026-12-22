import os
import subprocess
import sys
from contextlib import closing

import pytest

from ozma_sdk.widget_archive import DocumentStore


MODEL = {"type": "document", "revision": 1, "paragraphs": [[{"text": "hello"}]]}


def test_edited_collection_rolls_forward(tmp_path):
    with (
        DocumentStore(tmp_path / "src", "alice", "editor") as src,
        DocumentStore(tmp_path / "dst", "alice", "editor") as dst,
    ):
        src.save("notes", MODEL, 0)
        src.save(
            "budget", dict(type="table", columns=["A"], rows=[["one"]], revision=1), 0
        )
        change = dict(op="cell", row=0, column=0, before="one", value="two", revision=1)
        with pytest.raises(PermissionError):
            src.edit("budget", change, 1, lambda *_: False)
        assert (
            src.edit(
                "budget",
                change,
                1,
                lambda principal, app, doc, req: (
                    principal == "alice" and app == "editor" and doc == "budget"
                ),
            )
            == 2
        )
        path = tmp_path / "snapshot"
        pin = src.export(path, authorize=True, active_navigation={"document": "budget"})
        dst.import_archive(
            path, pin=pin, authorize=True, expected_versions={"budget": 0, "notes": 0}
        )
        assert (
            dst.load("budget")["model"]["rows"] == [["two"]]
            and dst.navigation()["document"] == "budget"
        )
        assert dst.load("notes") == src.load("notes")
        src.save("notes", dict(MODEL, revision=2), 1)
        next_path = tmp_path / "next"
        pin = src.export(next_path, authorize=True)
        dst.import_archive(
            next_path,
            pin=pin,
            authorize=True,
            expected_versions={"budget": 2, "notes": 1},
        )
        with DocumentStore(tmp_path / "divergent", "alice", "editor") as third:
            third.save("notes", dict(MODEL, paragraphs=[[{"text": "other"}]]), 0)
            with pytest.raises(ValueError, match="divergent"):
                third.import_archive(
                    next_path,
                    pin=pin,
                    authorize=True,
                    expected_versions={"budget": 0, "notes": 1},
                )
            assert third.load("budget") is None


def test_process_roundtrip_and_private_mode(tmp_path):
    db = tmp_path / "private.sqlite"
    archive = tmp_path / "archive.ozpk"
    with closing(DocumentStore(db, "alice", "app")) as store:
        store.save("doc", MODEL, 0)
        pin = store.export(archive, authorize=True, active_navigation={"route": "home"})
    assert os.stat(db).st_mode & 0o777 == 0o600
    code = """import sys
from ozma_sdk.widget_archive import DocumentStore
with DocumentStore(sys.argv[1], 'alice', 'app') as s:
 print(s.load('doc'))
"""
    out = subprocess.check_output([sys.executable, "-c", code, str(db)], text=True)
    assert "'hello'" in out
    target = tmp_path / "target.sqlite"
    with closing(DocumentStore(target, "alice", "app")) as store:
        store.import_archive(
            archive, pin=pin, authorize=True, expected_versions={"doc": 0}
        )
        assert store.navigation() == {"route": "home"}
        store.import_archive(
            archive, pin=pin, authorize=True, expected_versions={"doc": 1}
        )
        assert store.load("doc")["version"] == 1
        assert store.load("doc")["model"]["paragraphs"][0][0]["text"] == "hello"


def test_stale_import_is_atomic_and_conflicts_preserved(tmp_path):
    archive = tmp_path / "a.ozpk"
    with closing(DocumentStore(tmp_path / "src.db", "p", "a")) as src:
        src.save("one", MODEL, 0)
        src.save("two", MODEL, 0)
        pin = src.export(archive, authorize=True)
    with closing(DocumentStore(tmp_path / "dst.db", "p", "a")) as dst:
        changed = dict(MODEL, revision=2)
        dst.save("two", changed, 0)
        with pytest.raises(ValueError, match="stale"):
            dst.import_archive(
                archive, pin=pin, authorize=True, expected_versions={"one": 0, "two": 0}
            )
        assert dst.load("one") is None
        assert dst.load("two")["model"]["revision"] == 2


def test_authorization_scope_tamper_and_no_overwrite(tmp_path):
    archive = tmp_path / "a.ozpk"
    with closing(DocumentStore(tmp_path / "src.db", "p", "a")) as src:
        src.save("doc", MODEL, 0)
        with pytest.raises(PermissionError):
            src.export(archive)
        pin = src.export(archive, authorize=True)
        with pytest.raises(FileExistsError):
            src.export(archive, authorize=True)
    with pytest.raises(ValueError, match="scope"):
        with closing(DocumentStore(tmp_path / "other.db", "other", "a")) as other:
            other.import_archive(
                archive, pin=pin, authorize=True, expected_versions={"doc": 0}
            )
    bad = tmp_path / "bad.ozpk"
    raw = bytearray(archive.read_bytes())
    raw[0] ^= 1
    bad.write_bytes(raw)
    with closing(DocumentStore(tmp_path / "dst.db", "p", "a")) as dst:
        with pytest.raises(Exception):
            dst.import_archive(
                bad, pin=pin, authorize=True, expected_versions={"doc": 0}
            )
