import pytest

from ozma_sdk.scene_delta import OfflineScene, apply_patch, make_patch


def scene(x=0, opacity=1):
    return {
        "schema": "org.ozma.scene/1",
        "width": 800,
        "height": 600,
        "nodes": [
            {
                "id": "box",
                "kind": "rect",
                "x": x,
                "y": 0,
                "width": 40,
                "height": 40,
                "color": "#123456",
                "text": "",
                "scale": 1,
                "rotation": 0,
                "opacity": opacity,
                "parent": None,
            }
        ],
    }


def test_patch_is_revision_bound_and_authorized_before_return():
    old, new = scene(), scene(x=5)
    patch = make_patch(old, new)
    calls = []
    result = apply_patch(old, patch, lambda request: calls.append(request) or True)
    assert result == new
    assert len(calls) == 1
    with pytest.raises(ValueError):
        apply_patch(new, patch, lambda _: True)


def test_denied_patch_does_not_apply():
    patch = make_patch(scene(), scene(x=4))
    with pytest.raises(PermissionError):
        apply_patch(scene(), patch, lambda _: False)


def test_offline_preview_reconciles_and_retains_conflict():
    offline = OfflineScene(scene())
    offline.edit("box", "x", 12)
    offline.edit("box", "opacity", 0.5)
    patch = make_patch(scene(), scene(x=3, opacity=0.8))
    preview = offline.reconcile(patch, lambda _: True)
    assert preview["nodes"][0]["x"] == 12
    assert preview["nodes"][0]["opacity"] == 0.5
    assert offline.pending[("box", "x")] == (3, 12)
    assert offline.pending[("box", "opacity")] == (0.8, 0.5)
    assert ("box", "x") in offline.conflicts
    with pytest.raises(ValueError):
        offline.edit("box", "opacity", 4)
    assert offline.preview == preview
    with pytest.raises(ValueError, match="replayed"):
        offline.reconcile(patch, lambda _: True)


def test_noneditable_property_rejected():
    patch = make_patch(scene(), scene(x=2))
    patch["edits"][0]["property"] = "color"
    with pytest.raises(ValueError):
        apply_patch(scene(), patch, lambda _: True)


def test_disconnected_restart_conflict_and_stale_save(tmp_path):
    import sqlite3
    from ozma_sdk.scene_delta import PreviewStore

    path = tmp_path / "preview.db"

    def connect():
        return PreviewStore(
            sqlite3.connect(path), lambda s: s, lambda p, r, op: p != "denied"
        )

    store = connect()
    offline = OfflineScene(scene())
    offline.edit("box", "x", 90)
    patch = make_patch(scene(), scene(x=5))
    offline.reconcile(patch, lambda _: True)
    assert store.save("a", "deck", offline, expected_version=0) == 1
    store.db.close()
    store = connect()
    with pytest.raises(PermissionError):
        store.restore("denied", "deck", scene())
    with pytest.raises(ValueError):
        store.restore("a", "deck", scene())
    assert store.restore("b", "deck", scene())[0] == 0
    version, fresh = store.restore("a", "deck", scene(x=5))
    assert (
        version == 1
        and fresh.conflicts == {("box", "x")}
        and fresh.preview == scene(x=90)
    )
    with pytest.raises(ValueError, match="replayed"):
        fresh.reconcile(patch, lambda _: True)
    fresh.edit("box", "x", 5)
    assert not fresh.conflicts and not fresh.pending
    assert store.save("a", "deck", fresh, expected_version=version) == 2
    with pytest.raises(ValueError):
        store.save("a", "deck", offline, expected_version=version)
    store.db.close()
