// SPDX-License-Identifier: MIT
// Shared, synchronous document transitions. The host owns I/O and confirmation.
function createOzmaWorkspace() {
  let policy,
    textOnly = false;
  let docs,
    selected = null,
    next = 0,
    changes = 0,
    saved = 0;
  let pending = null,
    ticket = 0,
    failure = "",
    firstEdit = null,
    due = null,
    conflict = false;
  const journal = [];
  let units = 0,
    selectionEpoch = 0;
  const entry = (name, data) => ({ id: `doc-${++next}`, name, data });
  const current = () => docs.find((d) => d.id === selected);
  function discard(i) {
    units -= journal[i].value.length;
    journal.splice(i, 1);
  }
  function record(doc, direction) {
    const value = JSON.stringify(doc.data);
    journal.push({ id: doc.id, direction, value });
    units += value.length;
    // One bound for the entire workspace, including redo. Units are UTF-16.
    while (journal.length > 50 || units > 4 * 1024 * 1024) discard(0);
  }
  function forget(id, direction) {
    for (let i = journal.length - 1; i >= 0; i--) {
      const e = journal[i];
      if (e.id === id && (!direction || direction === e.direction)) discard(i);
    }
  }
  function history(direction) {
    for (let i = journal.length - 1; i >= 0; i--)
      if (journal[i].id === selected && journal[i].direction === direction)
        return i;
    return -1;
  }
  return function dispatch(e) {
    if (!docs && e.type !== "load") throw new Error("Workspace not loaded");
    const doc = docs && current();
    const before = changes;
    const now = Date.now();
    let payload;
    switch (e.type) {
      case "load": {
        if (docs) throw new Error("Already loaded");
        policy = e.saveIntent;
        if (
          policy?.task !== "save" ||
          policy.control !== "commit" ||
          policy.conflict !== "retain-and-stop" ||
          policy.completion !== "owner-committed" ||
          !Number.isInteger(policy.trigger?.afterIdleMs) ||
          !Number.isInteger(policy.trigger.maxWaitMs) ||
          policy.trigger.afterIdleMs < 100 ||
          policy.trigger.maxWaitMs > 60000 ||
          policy.trigger.afterIdleMs > policy.trigger.maxWaitMs ||
          !Array.isArray(policy.flushOn) ||
          !policy.flushOn.includes("leave") ||
          !Array.isArray(policy.retryOn) ||
          !policy.retryOn.includes("explicit") ||
          (policy.recovery !== null &&
            (policy.recovery?.storage !== "device-opt-in" ||
              !Number.isInteger(policy.recovery.afterIdleMs) ||
              policy.recovery.afterIdleMs < 50 ||
              policy.recovery.afterIdleMs > policy.trigger.afterIdleMs))
        )
          throw new Error("Unsupported save intent");
        textOnly = e.textOnly === true;
        const files = textOnly
          ? [{ name: e.title, data: e.raw }]
          : e.raw
            ? JSON.parse(e.raw).files
            : [{ name: e.title + " document", data: null, slot: e.slot }];
        if (
          !Array.isArray(files) ||
          files.some(
            (f) =>
              !f ||
              typeof f.name !== "string" ||
              !f.name ||
              !Object.hasOwn(f, "data"),
          )
        )
          throw new Error("Invalid document collection");
        docs = files.map((f) => ({
          ...entry(f.name, f.data),
          slot: f.slot === "primary" ? "primary" : undefined,
        }));
        selected = docs[0]?.id ?? null;
        if (e.dirty) {
          changes++;
          conflict = !!e.conflict;
          if (conflict) failure = "Conflict — recovered draft retained";
        }
        break;
      }
      case "select":
        if (!docs.some((d) => d.id === e.id))
          throw new Error("Unknown document");
        if (selected !== e.id) selectionEpoch++;
        selected = e.id;
        break;
      case "new":
      case "import": {
        let name = "Untitled";
        if (e.type === "import") {
          if (typeof e.name !== "string" || !e.name || e.data === undefined)
            throw new Error("Invalid import");
          name = e.name;
        } else {
          const names = new Set(docs.map((d) => d.name));
          for (let n = 2; names.has(name); n++) name = `Untitled ${n}`;
        }
        const added = entry(name, e.type === "new" ? null : e.data);
        docs.push(added);
        selected = added.id;
        changes++;
        break;
      }
      case "rename":
      case "delete":
      case "edit":
      case "undo":
      case "redo": {
        if (!doc || e.id !== selected) throw new Error("Stale document");
        if (e.type === "rename") {
          if (typeof e.name !== "string" || !e.name.trim())
            throw new Error("Invalid title");
          doc.name = e.name.trim();
        } else if (e.type === "delete") {
          if (e.confirmed !== true) throw new Error("Confirmation required");
          const index = docs.indexOf(doc);
          forget(selected);
          docs.splice(index, 1);
          selected = docs[Math.min(index, docs.length - 1)]?.id ?? null;
        } else if (e.type === "edit") {
          if (e.data === undefined) throw new Error("Missing document data");
          forget(selected, "redo");
          record(doc, "undo");
          doc.data = e.data;
        } else {
          const i = history(e.type);
          if (i < 0) break;
          const restored = JSON.parse(journal[i].value);
          discard(i);
          record(doc, e.type === "undo" ? "redo" : "undo");
          doc.data = restored;
        }
        changes++;
        break;
      }
      case "export":
        payload = textOnly
          ? doc.data
          : JSON.stringify({
              files: docs.map(({ name, data, slot }) => ({ name, data, slot })),
            });
        break;
      case "save":
        if (pending) throw new Error("Save already pending");
        payload = textOnly
          ? doc.data
          : JSON.stringify({
              files: docs.map(({ name, data, slot }) => ({ name, data, slot })),
            });
        pending = { ticket: ++ticket, changes };
        firstEdit = due = null;
        failure = "";
        break;
      case "receipt":
        if (!pending || pending.ticket !== e.ticket)
          throw new Error("Stale save receipt");
        conflict = !e.ok && !!e.conflict;
        if (e.ok === true) saved = pending.changes;
        else {
          firstEdit = due = null;
          failure = conflict
            ? "Conflict — changes retained"
            : "Save failed — changes retained in this window";
        }
        pending = null;
        break;
      case "snapshot":
        break;
      default:
        throw new Error("Unsupported workspace event");
    }
    const dirty = changes !== saved;
    // Coalesce bursts, but keep making progress during continuous editing.
    // On failure only a fresh edit, explicit retry or reconnect may restart I/O.
    if (
      before !== changes &&
      !conflict &&
      (!failure || policy.retryOn.includes("edit"))
    ) {
      firstEdit ??= now;
      due = Math.min(
        firstEdit + policy.trigger.maxWaitMs,
        now + policy.trigger.afterIdleMs,
      );
    }
    return {
      documents: docs.map(({ id, name }) => ({ id, name })),
      selected,
      generation: changes + selectionEpoch,
      data: current()?.data ?? null,
      dirty,
      conflict,
      failed: !!failure,
      flushOn: conflict ? [] : failure ? policy.retryOn : policy.flushOn,
      checkpointAfter: policy.recovery?.afterIdleMs ?? null,
      saveAfter: pending || due === null ? null : Math.max(0, due - now),
      ticket: pending?.ticket ?? null,
      payload,
      canUndo: history("undo") >= 0,
      canRedo: history("redo") >= 0,
      status:
        failure || (pending ? "Saving…" : dirty ? "Unsaved changes" : "Saved"),
    };
  };
}
globalThis.createOzmaWorkspace = createOzmaWorkspace;
globalThis.ozmaWorkspace = createOzmaWorkspace();

// Hosts deliver events and perform owner I/O. The workspace decides when to save.
globalThis.ozmaSaveDriver = function (api, mounted, apply, checkpoint) {
  let view, timer, inFlight;
  async function flush(reason = "timer") {
    if (!mounted() || !view) return false;
    if (reason !== "timer" && !view.flushOn.includes(reason))
      return !view.dirty;
    clearTimeout(timer);
    while (view.dirty) {
      if (view.conflict) return false;
      const startSave = !inFlight;
      const elapsedTimer = timer;
      if (startSave) {
        const { ticket, payload } = apply({ type: "save" });
        const send = () => checkpoint("send")
          .then((saved) => saved === false ? { ok: false, blocked: true } : api.save(payload))
          .catch(() => ({ ok: false }))
          .then(async (result) => {
            apply({ type: "receipt", ticket, ...result });
            if (!result.blocked) await checkpoint("receipt");
            return result.ok;
          });
        inFlight = (api.withSender ? api.withSender(send) : send())
          .finally(() => {
            inFlight = null;
          });
      }
      if (!(await inFlight)) return false;
      // The receipt schedules later edits under their own idle/deadline
      // budget. Only continue a timer that expired during checkpoint if no
      // newer edit replaced it. Departure still drains pending edits.
      if (reason === "timer" && (startSave || timer !== elapsedTimer))
        return !view.dirty;
      clearTimeout(timer);
    }
    return true;
  }
  return {
    flush,
    get saving() {
      return !!inFlight;
    },
    cancel() {
      clearTimeout(timer);
    },
    update(snapshot) {
      view = snapshot;
      clearTimeout(timer);
      if (view.saveAfter !== null) timer = setTimeout(flush, view.saveAfter);
      api.pending(view.dirty ? flush : null);
    },
  };
};
