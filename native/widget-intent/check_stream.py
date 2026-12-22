"""Cross-runtime tests of the C ABI, including rejected input."""

import ctypes as c
import json
import sys
from pathlib import Path
from ozma_sdk.widget_intent import PROFILE, compile_tree
from ozma_sdk.widget_stream import Observer, apply

out = Path(sys.argv[1]).resolve()
lib = c.CDLL(str(out / "libozma_widget_intent.so"))
lib.ozma_widget_free.argtypes = [c.c_void_p]
lib.ozma_widget_free.restype = None


def call(name, a, b):
    fn = getattr(lib, "ozma_widget_" + name)
    fn.restype = c.c_void_p
    fn.argtypes = [c.c_char_p, c.c_char_p]
    ptr = fn(json.dumps(a).encode(), json.dumps(b).encode())
    if not ptr:
        return None
    try:
        return json.loads(c.string_at(ptr))
    finally:
        lib.ozma_widget_free(ptr)


source = json.loads((out / "gtk-records.json").read_text())
bindings = {
    key: dict(
        contract="editor",
        revision="1",
        operation=key,
        permissions=["write"],
        confirmation=True,
    )
    for key in ["save", "name", "ok"]
}
nodes = source["intent"]["extensions"][PROFILE]["nodes"]
bound = call("bind", source, bindings)
assert bound == compile_tree("editor", nodes, bindings)
for key, event, value, want in [
    ("save", "activate", "", None),
    ("name", "submit", "text", "text"),
    ("ok", "toggle", "false", False),
]:
    msg = dict(
        id=key, event=event, value=value, revision=bound["application"]["revision"]
    )
    proposal = call("propose", bound, msg)
    assert proposal["task"] == bindings[key] and proposal["value"] == want
    assert (
        call("propose", source, msg) is None
        and call("propose", bound, dict(msg, revision="old")) is None
    )
frames = []
owner_type = c.CFUNCTYPE(c.c_int, c.c_char_p, c.c_void_p)
lib.ozma_widget_dispatch.argtypes = [c.c_char_p, c.c_char_p, owner_type, c.c_void_p]
calls = []


@owner_type
def owner(proposal, _):
    calls.append(json.loads(proposal))
    return 1


for revision, expected in [("stale", 0), (bound["application"]["revision"], 1)]:
    event = dict(id="save", event="activate", value="", revision=revision)
    assert (
        lib.ozma_widget_dispatch(
            json.dumps(bound).encode(), json.dumps(event).encode(), owner, None
        )
        == expected
    )
assert len(calls) == 1 and calls[0]["target"] == "invoke.save"
observer = Observer(lambda: compile_tree("editor", nodes, bindings), frames.append)
observer.tick()
nodes[1]["label"] = "Updated 📝"
observer.tick()
old = None
for frame in frames:
    expected = apply(old, frame)
    assert call("apply", old, frame) == expected
    assert apply(old, call("difference", old, expected)) == expected
    assert call("apply", expected, frame) is None
    old = expected
