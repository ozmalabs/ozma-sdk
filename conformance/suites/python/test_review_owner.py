import pytest

from ozma_sdk.review_owner import ReviewOwner
from ozma_sdk.widget_archive import DocumentStore


def test_authorized_history_decision(tmp_path):
    import json
    from ozma_sdk.widget_history import History

    with DocumentStore(tmp_path / "db", "alice", "writer") as store:
        history = History(store)
        history.commit(
            "doc",
            dict(type="document", revision=1, paragraphs=[[dict(text="old")]]),
            0,
            lambda *_: True,
        )
        owner = ReviewOwner(
            store,
            {"a": "alice", "b": "bob"}.__getitem__,
            lambda actor, p, a, k, op, s: actor == p or op != "write",
            history=history,
        )
        run = store.load("doc")["model"]["paragraphs"][0][0]
        proposal = dict(
            revision=1,
            op="replace_run",
            paragraph=0,
            run=0,
            before=run,
            value=dict(run, text="new"),
        )
        seq = owner.submit(
            "b",
            "doc",
            request="new",
            version=1,
            operation="suggest",
            text=json.dumps(proposal),
        )
        decision = dict(request="decide", version=1, operation="accept", subject=seq)
        with pytest.raises(PermissionError):
            owner.submit("b", "doc", **decision)
        assert store.load("doc")["version"] == 1
        assert (
            owner.submit("a", "doc", **decision)
            == owner.submit("a", "doc", **decision)
            == 2
        )
        assert history.revision("doc", 2)["model"]["paragraphs"][0][0]["text"] == "new"
        assert [e["actor"] for e in owner.events("a", "doc")] == ["bob", "alice"]


def test_authenticated_review(tmp_path):
    with DocumentStore(tmp_path / "db", "alice", "writer") as store:
        store.save("doc", {"type": "document", "revision": 1, "paragraphs": []}, 0)
        sessions = {"s1": "alice", "s2": "bob", "s3": "eve"}
        owner = ReviewOwner(
            store,
            sessions.__getitem__,
            lambda actor, principal, app, key, op, subject: (
                actor == principal or actor == "bob" and op in ("reply", "read")
            ),
        )
        request = {
            "request": "one",
            "version": 1,
            "operation": "comment",
            "text": "Check",
        }
        assert (
            owner.submit("s1", "doc", **request)
            == owner.submit("s1", "doc", **request)
            == 1
        )
        with pytest.raises(ValueError):
            owner.submit("s1", "doc", **dict(request, text="different"))
        owner.submit(
            "s2",
            "doc",
            request="two",
            operation="reply",
            version=1,
            subject=1,
            text="Done",
        )
        assert [e["actor"] for e in owner.events("s1", "doc")] == ["alice", "bob"]
        with pytest.raises(PermissionError):
            owner.events("s3", "doc")
        with pytest.raises(PermissionError):
            owner.submit(
                "s2", "doc", request="three", operation="resolve", version=1, subject=1
            )
        owner.submit(
            "s1", "doc", request="three", operation="resolve", version=1, subject=1
        )
        with pytest.raises(ValueError):
            owner.submit(
                "s2",
                "doc",
                request="four",
                operation="reply",
                version=1,
                subject=1,
                text="More",
            )
