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
root=w.root;w.move_node('child',None);assert w.root is root and len(w.model['nodes'])==2
if toolkit=='gtk4':f.set_text('stale');f.emit('activate')
else:f.setText('stale');f.returnPressed.emit()
assert len(calls)==2
doc=dict(type='document',revision=1,paragraphs=[[dict(text='first',bold=True),dict(text='second',italic=True)]])
w=NativeEditor(toolkit,doc,commit=lambda request:propose_edit(w.model,request,lambda _:True))
for i in (1,0):
 f=w.fields[(0,i)]
 if toolkit=='gtk4':f.set_text('updated');f.emit('activate')
 else:f.setText('updated');f.returnPressed.emit()
assert w.model['revision']==3 and w.model['paragraphs'][0][1]['italic'] and w.model['paragraphs'][0][0]['bold']
root=w.root;w.insert_paragraph(0,[dict(text='one\ntwo',bold=True)]);assert w.root is root
field=w.fields[(0,0)]
if toolkit=='gtk4':
 from gi.repository import Gtk,Gdk
 field.get_buffer().set_text('new\ntext')
 controller=next(c for c in field.observe_controllers() if isinstance(c,Gtk.EventControllerKey))
 controller.emit('key-pressed',Gdk.KEY_Return,0,Gdk.ModifierType.CONTROL_MASK)
else:
 from PyQt5.QtWidgets import QShortcut
 field.setPlainText('new\ntext');field.findChild(QShortcut).activated.emit()
assert w.model['paragraphs'][0][0]['text']=='new\ntext' and w.model['revision']==5
w.format_range(1,5,bold=True,italic=False)
assert w.model['revision']==6 and ''.join(r['text'] for r in w.model['paragraphs'][0])=='new\ntext'
denied=NativeEditor(toolkit,doc,commit=lambda request: (_ for _ in ()).throw(PermissionError()))
try: denied.format_range(0,1,bold=True,italic=False)
except PermissionError: pass
else: raise AssertionError('denied formatting accepted')
from ozma_sdk.widget_edit import propose_edit
try: propose_edit(doc,dict(revision=0,op='format_range',start=0,end=1,bold=True,italic=False),lambda _:True)
except ValueError: pass
else: raise AssertionError('stale formatting accepted')
w.format_range(2,11,bold=False,italic=True)
assert w.model['paragraphs'][1][0]['italic']
w=NativeEditor(toolkit,doc,commit=lambda request:propose_edit(w.model,request,lambda _:True))
f=w.fields[(0,1)]
if toolkit=='gtk4':f.select_region(1,3)
else:f.setSelection(1,2)
w.format_selection(bold=True,italic=False)
assert w.model['paragraphs'][0][2]['text']=='ec' and w.model['paragraphs'][0][2]['bold']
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
