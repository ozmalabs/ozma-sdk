import pytest
from ozma_sdk.review_owner import ReviewOwner
from ozma_sdk.widget_archive import DocumentStore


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
