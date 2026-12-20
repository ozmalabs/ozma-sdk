// SPDX-License-Identifier: MIT
// Keep one in-flight splice. Never overwrite an unacknowledged local draft.
function liveTyping(request, render) {
  const box = document.getElementById("live");
  const status = document.getElementById("liveStatus");
  const reload = document.getElementById("reloadLive");
  let base,
    latest,
    timer,
    sending = false,
    blocked = false,
    composing = false;
  function sync(state) {
    base = state;
    if (box.value !== state.text) {
      const me = state.people.find((p) => p.me);
      box.value = state.text;
      const units = (n) => [...state.text].slice(0, n).join("").length;
      box.setSelectionRange(units(me.start), units(me.end));
    }
    status.textContent = "Saved";
  }
  function update(state) {
    latest = state;
    document.getElementById("direct").hidden = state.tracking;
    if (
      !base ||
      (!blocked && !sending && !composing && box.value === base.text)
    )
      sync(state);
  }
  function mark() {
    if (!base || sending || blocked || box.value !== base.text) return;
    const points = (n) => [...box.value.slice(0, n)].length;
    request("/presence", {
      revision: base.revision,
      start: points(box.selectionStart),
      end: points(box.selectionEnd),
    }).catch(() => {});
  }
  function schedule() {
    clearTimeout(timer);
    status.textContent = "Saving…";
    timer = setTimeout(flush, 180);
  }
  async function flush() {
    if (sending || blocked || composing) return;
    const draft = box.value;
    if (draft === base.text) return sync(latest);
    const a = [...base.text],
      b = [...draft];
    let start = 0,
      tail = 0;
    while (start < a.length && a[start] === b[start]) start++;
    while (
      tail < Math.min(a.length, b.length) - start &&
      a[a.length - tail - 1] === b[b.length - tail - 1]
    )
      tail++;
    sending = true;
    try {
      const state = await request("/splice", {
        revision: base.revision,
        start,
        end: a.length - tail,
        before: a.slice(start, a.length - tail).join(""),
        after: b.slice(start, b.length - tail).join(""),
        track: false,
      });
      render(state);
      base = state;
      if (box.value !== draft && state.text !== draft)
        throw new Error("Concurrent edit while typing");
      if (box.value === draft) sync(latest);
      else schedule();
    } catch (error) {
      blocked = true;
      box.readOnly = true;
      reload.hidden = false;
      status.textContent = `${error.message}. Copy your draft before reloading.`;
    } finally {
      sending = false;
      mark();
    }
  }
  reload.onclick = () => {
    blocked = false;
    box.readOnly = false;
    reload.hidden = true;
    sync(latest);
  };
  box.oncompositionstart = () => {
    composing = true;
  };
  box.oncompositionend = () => {
    composing = false;
    schedule();
  };
  box.oninput = schedule;
  box.onselect = box.onkeyup = box.onclick = mark;
  window.addEventListener("beforeunload", (event) => {
    if (base && (sending || box.value !== base.text)) {
      event.preventDefault();
      event.returnValue = true;
    }
  });
  return { update, active: () => document.activeElement === box };
}
