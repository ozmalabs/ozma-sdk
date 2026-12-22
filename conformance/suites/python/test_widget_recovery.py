import os
import subprocess
import sys

import pytest

from ozma_sdk.widget_session import DraftStore, Drafts


def test_store_cross_process_conflict_and_scope(tmp_path):
    from ozma_sdk.widget_intent import compile_tree

    node = {
        "id": "name",
        "parent": None,
        "role": "text-input",
        "label": "Name",
        "visible": True,
        "enabled": True,
    }
    records = compile_tree("app", [node])
    draft = Drafts(records, ["name"])
    draft.values = {"name": ("hello", 1, 1, False)}
    path = tmp_path / "drafts.sqlite"
    store = DraftStore(path, "alice", "app")
    version = store.save(draft, 0, ["screen:1", "field:name"])
    assert version == 1
    assert os.stat(path).st_mode & 0o777 == 0o600

    script = """from ozma_sdk.widget_session import DraftStore, Drafts
from ozma_sdk.widget_intent import compile_tree
r=compile_tree('app',[{'id':'name','parent':None,'role':'text-input','label':'Name','visible':True,'enabled':True}])
d=Drafts(r,['name']); s=DraftStore(%r,'alice','app'); v,n=s.load(d); assert (v,n,d.values)==(1,['screen:1','field:name'],{'name':('hello',1,1,False)})
""" % str(path)
    subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
    )
    with pytest.raises(ValueError, match="conflict"):
        store.save(draft, 0, [])
    other = DraftStore(path, "bob", "app")
    other_drafts = Drafts(records, ["name"])
    assert other.load(other_drafts) == (0, None)
    other_drafts.values = {"name": ("bob", 0, 0, False)}
    assert other.save(other_drafts, 0, ["screen:other"]) == 1
    assert store.load(Drafts(records, ["name"]))[1] == ["screen:1", "field:name"]
    changed = Drafts(compile_tree("app", [dict(node, label="Changed")]), ["name"])
    changed.values = draft.values
    with pytest.raises(PermissionError):
        store.save(changed, 1, [])
    with pytest.raises(PermissionError):
        store.load(changed)
    assert store.clear(1) == 2
    assert store.load(Drafts(records, ["name"])) == (2, None)
    store.close()
    other.close()


def test_cross_toolkit_restart(tmp_path):
    if not os.getenv("DISPLAY"):
        pytest.skip("virtual display required")
    pytest.importorskip("gi")
    pytest.importorskip("PyQt5")
    common = """
from ozma_sdk.widget_session import DraftStore,Drafts
from ozma_sdk.widget_intent import compile_tree
import sys
records=compile_tree('editor',[dict(id='name',role='text-input',parent=None,label='Name',enabled=True,visible=True)])
store=DraftStore(sys.argv[1],'alice','editor');draft=Drafts(records,['name'])
"""
    for code in [
        """
from ozma_sdk.gtk_intent import render
entry=render(records);entry.set_text('a📝draft');entry.select_region(1,3)
draft.capture(records,{'name':entry});assert store.save(draft,0,['doc','name'])==1
""",
        """
from PyQt5.QtWidgets import QApplication
from ozma_sdk.qt_intent import render
app=QApplication([]);entry=render(records);app.processEvents()
assert store.load(draft)==(1,['doc','name']);draft.restore(records,{'name':entry})
assert entry.text()=='a📝draft' and entry.selectedText()=='📝d'
""",
    ]:
        subprocess.run(
            [sys.executable, "-c", common + code, tmp_path / "state"],
            timeout=15,
            check=True,
        )
