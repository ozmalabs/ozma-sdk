import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize("toolkit", ["gtk4", "qt5"])
def test_native_tree_editor_enter_commit(toolkit):
    if not os.getenv("DISPLAY"):
        pytest.skip("display required")
    pytest.importorskip("gi" if toolkit == "gtk4" else "PyQt5")
    code = r"""
from ozma_sdk.program_editor import NativeEditor
m={"type":"tree","revision":7,"nodes":[{"id":"root","label":"Before","children":[{"id":"child","label":"Nested","children":[]}]}]}
calls=[]
from ozma_sdk.widget_edit import propose_edit
toolkit=%r
w=NativeEditor(toolkit,m,commit=lambda request: calls.append(request) or propose_edit(w.model,request,lambda _:True))
assert set(w.fields)=={("root",),("child",)}
f=w.fields[("root",)]
if %r == "gtk4":
 f.set_text("After"); f.emit("activate")
else:
 f.setText("After"); f.returnPressed.emit()
assert calls and calls[0]["op"] == "rename"
assert w.model["nodes"][0]["label"] == "After" and w.model["revision"] == 8
doc=dict(type='document',revision=1,paragraphs=[[dict(text='first',bold=True),dict(text='second',italic=True)]])
w=NativeEditor(toolkit,doc,commit=lambda request:propose_edit(w.model,request,lambda _:True))
for i in (1,0):
 f=w.fields[(0,i)]
 if toolkit=='gtk4':f.set_text('updated');f.emit('activate')
 else:f.setText('updated');f.returnPressed.emit()
assert w.model['revision']==3 and w.model['paragraphs'][0][1]['italic'] and w.model['paragraphs'][0][0]['bold']
"""
    env = os.environ.copy()
    env.update(GTK_A11Y="none", QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", code % (toolkit, toolkit)],
        env=env,
        capture_output=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr.decode()
