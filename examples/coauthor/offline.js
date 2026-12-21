// SPDX-License-Identifier: MIT
// A deliberately explicit, local-only draft editor.
(function () {
  "use strict";

  window.offlineEditor = function (host, request, render) {
    const make = (tag, id, text) => {
      const node = document.createElement(tag);
      node.id = id;
      if (text) node.textContent = text;
      return node;
    };
    host.replaceChildren();
    const label = make("label", "offlineLabel", "Offline draft");
    const textarea = make("textarea", "offlineText");
    label.htmlFor = textarea.id;
    const start = make("button", "offlineStart", "Start draft from accepted text");
    start.type = "button";
    const send = make("button", "offlineSend", "Submit tracked proposal");
    send.type = "button";
    const discard = make("button", "offlineDiscard", "Discard draft");
    discard.type = "button";
    const status = make("p", "offlineStatus", "Join to load your local draft.");
    status.setAttribute("role", "status");
    host.append(label, textarea, start, send, discard, status);

    let state = null;
    let storageKey = null;
    let draft = null;
    let generation = 0;
    let busy = false;
    let saved = null;
    let unsaved = false;
    const stale = () => {
      generation++;
      setBusy(true);
      unsaved = !!draft;
      status.textContent = 'Draft changed in another tab. Copy your text before reloading.';
      textarea.disabled = false;
      textarea.readOnly = true;
    };
    window.addEventListener('storage', event => {
      if (storageKey && (event.key === storageKey || event.key === null)) stale();
    });
    window.addEventListener('beforeunload', event => {
      if (unsaved) { event.preventDefault(); event.returnValue = true; }
    });
    const persist = () => {
      if (storageKey && draft !== null) {
        try {
          if (localStorage.getItem(storageKey) !== saved) { stale(); return false; }
          const data = JSON.stringify(draft);
          localStorage.setItem(storageKey, data);
          saved = data;
          unsaved = false;
        } catch { unsaved = true; status.textContent = 'Storage unavailable. Copy your draft before leaving.'; return false; }
      }
      return true;
    };
    const setBusy = (value) => {
      busy = value;
      textarea.disabled = value || !draft || draft.sent;
      start.disabled = value || !!draft;
      send.disabled = value || !draft || draft.sent;
      discard.disabled = value || !draft;
    };
    const update = (next) => {
      state = next;
      const me = Array.isArray(next.people) && next.people.find((p) => p.me);
      if (!me || next.resource_id == null) {
        status.textContent = "Join to load your local draft.";
        return;
      }
      const key = `ozma-offline:${JSON.stringify([next.resource_id, me.name])}`;
      if (key !== storageKey) {
        storageKey = key;
        textarea.readOnly = false;
        try {
          saved = localStorage.getItem(key);
          draft = JSON.parse(saved);
          if (draft !== null && (typeof draft.content !== 'string' || typeof draft.base !== 'string' || typeof draft.id !== 'string' || !Number.isSafeInteger(draft.revision))) throw new Error();
        }
        catch { status.textContent='Storage unavailable.'; setBusy(true); return; }
        textarea.value = draft?.content ?? "";
        generation++;
        setBusy(false);
        status.textContent = draft === null ? 'Start a draft to save this document on this device.' : draft.sent?'Proposal submitted.':'Draft restored from this device.';
      }
    };
    textarea.addEventListener("input", () => {
      if (busy || !draft || draft.sent) return;
      draft.content = textarea.value;
      draft.id=crypto.randomUUID();
      generation++;
      if (!persist()) return;
      status.textContent = "Draft saved locally; not submitted.";
    });
    start.addEventListener("click", () => {
      if (!state || busy || draft) return;
      draft = {base:state.text,revision:state.revision,content:state.text,id:crypto.randomUUID(),sent:false};
      textarea.value = draft.content;
      setBusy(false);
      generation++;
      if (!persist()) {
        if (!busy) { draft = null; textarea.value = ''; unsaved = false; setBusy(false); }
        return;
      }
      status.textContent = "Draft started from accepted text; not submitted.";
    });
    discard.addEventListener("click", () => {
      if (busy) return;
      try {
        if (localStorage.getItem(storageKey) !== saved) return stale();
        localStorage.removeItem(storageKey);
      } catch { status.textContent = 'Could not remove the stored draft.'; return; }
      saved = null;
      unsaved = false;
      generation++;
      draft = null;
      textarea.value = "";
      setBusy(false);
      status.textContent = "Draft discarded.";
    });
    send.addEventListener("click", async () => {
      if (!state || draft === null || busy) return;
      const snapshot = state;
      if(draft.sent || draft.base===draft.content) {status.textContent='No unsent changes.';return;}
      const content = draft.content;
      const key = storageKey;
      const serial = generation;
      const original = [...draft.base];
      const replacement = [...content];
      let prefix = 0;
      while (prefix < original.length && prefix < replacement.length && original[prefix] === replacement[prefix]) prefix++;
      let suffix = 0;
      while (suffix < original.length - prefix && suffix < replacement.length - prefix && original[original.length - 1 - suffix] === replacement[replacement.length - 1 - suffix]) suffix++;
      setBusy(true);
      status.textContent = "Submitting tracked proposal…";
      try {
        const result = await request("/submit", {
          branch: {
            id: draft.id,
            resource_id: snapshot.resource_id,
            revision: draft.revision,
            base: draft.base,
            edits: [{
              start: prefix,
              end: original.length - suffix,
              after: replacement.slice(prefix, replacement.length - suffix).join(""),
            }],
          },
        });
        if (generation === serial && storageKey === key) {
          draft.sent=true;
          const stored = persist();
          // The server may have refreshed accepted text, but never consume the local draft implicitly.
          render(result);
          if (stored) status.textContent = "Proposal submitted; draft retained until you discard it.";
        }
      } catch (error) {
        if (generation === serial && storageKey === key)
          status.textContent = `Submission failed; draft retained. ${error?.message || ""}`;
      } finally {
        if (generation === serial && storageKey === key) setBusy(false);
      }
    });
    return { update, canLeave: () => !unsaved && !busy || (!draft && !unsaved), leave() {generation++;state=null;draft=null;storageKey=null;textarea.value='';} };
  };
})();
