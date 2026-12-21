(() => {
  "use strict";
  const clone = (x) => JSON.parse(JSON.stringify(x));
  function ozmaBoards(host, api) {
    if (!host || typeof api !== "function")
      throw new TypeError("host and api required");
    const root = document.createElement("section");
    root.className = "ozboards";
    const el = (tag, text, parent = root) => {
      const n = document.createElement(tag);
      if (text !== undefined) n.textContent = text;
      parent.appendChild(n);
      return n;
    };
    const title = el("input");
    title.placeholder = "Board title";
    title.setAttribute("aria-label", "Board title");
    const create = el("button", "Create board");
    create.type = "button";
    const select = el("select");
    select.setAttribute("aria-label", "Shared board");
    const blank = el("option", "Shared board", select);
    blank.value = "";
    const status = el("div");
    status.setAttribute("role", "status");
    const member = el("input");
    member.placeholder = "Member";
    member.setAttribute("aria-label", "Member");
    const grant = el("button", "Grant"),
      revoke = el("button", "Revoke");
    grant.type = revoke.type = "button";
    const actions = el("div");
    const saveButton = el("button", "Reload", actions),
      exportButton = el("button", "Export draft JSON", actions);
    const versionLine = el("div"),
      membersLine = el("div"),
      history = el("div"),
      editor = el("div");
    let generation = 0,
      current = null,
      version = null,
      base = null,
      local = null,
      dirty = false,
      saving = false,
      blocked = false,
      timer = null,
      poll = null,
      stopped = false;
    function attached() {
      return !stopped && root.isConnected;
    }
    function msg(s) {
      status.textContent = s;
    }
    function setVersion(v) {
      version = v;
      versionLine.textContent = "Version " + v;
    }
    function draw(doc) {
      editor.inert = false;
      local = clone(doc || { nodes: [], edges: [], ink: [] });
      dirty = false;
      base = clone(local);
      editor.replaceChildren();
      window.ozmaDraw(editor, local, changed);
    }
    function changed(doc) {
      if (!current || blocked) return;
      local = clone(doc);
      dirty = true;
      msg("Unsaved changes");
      clearTimeout(timer);
      timer = setTimeout(save, 500);
    }
    function merge(baseDoc, mine, theirs) {
      const out = clone(theirs),
        conflicts = [];
      for (const key of ["nodes", "edges"]) {
        const maps = [
          baseDoc[key] || [],
          mine[key] || [],
          theirs[key] || [],
        ].map((a) => new Map(a.map((x) => [String(x.id), x])));
        const [b, m, t] = maps,
          result = new Map(t);
        for (const id of new Set([...b.keys(), ...m.keys()])) {
          const bv = b.get(id),
            mv = m.get(id),
            tv = t.get(id),
            eq = (x, y) => JSON.stringify(x) === JSON.stringify(y);
          if (eq(bv, mv)) continue;
          if (eq(bv, tv) || eq(mv, tv)) {
            if (mv === undefined) result.delete(id);
            else result.set(id, mv);
          } else conflicts.push(key + ":" + id);
        }
        out[key] = [...result.values()];
      }
      for (const key of new Set([
        ...Object.keys(baseDoc),
        ...Object.keys(mine),
        ...Object.keys(theirs),
      ]))
        if (!["nodes", "edges", "ink"].includes(key)) {
          const b = baseDoc[key],
            m = mine[key],
            t = theirs[key],
            eq = (x, y) => JSON.stringify(x) === JSON.stringify(y);
          if (!eq(b, m)) {
            if (eq(b, t) || eq(m, t)) out[key] = clone(m);
            else conflicts.push(key);
          }
        }
      if (
        JSON.stringify(baseDoc.ink || []) !== JSON.stringify(mine.ink || [])
      ) {
        if (
          JSON.stringify(baseDoc.ink || []) === JSON.stringify(theirs.ink || [])
        )
          out.ink = clone(mine.ink || []);
        else conflicts.push("ink");
      }
      return { doc: out, conflicts };
    }
    async function read(id, preserve) {
      const g = generation,
        entryVersion = version;
      try {
        const r = await api("read", { id });
        if (!attached() || g !== generation || current !== id) return;
        if (!preserve && (dirty || saving || version !== entryVersion)) return;
        setVersion(r.version);
        members(r.members || []);
        if (preserve && dirty) {
          const m = merge(base, local, r.doc);
          if (m.conflicts.length) {
            blocked = true;
            editor.inert = true;
            msg(
              "Conflict: your changes are preserved. Export the draft or Reload to discard them.",
            );
            return;
          }
          base = clone(r.doc);
          local = m.doc;
          dirty = true;
          editor.replaceChildren();
          window.ozmaDraw(editor, local, changed);
          msg("Remote changes merged; saving");
          clearTimeout(timer);
          timer = setTimeout(save, 500);
        } else draw(r.doc);
        await loadHistory(id, g);
      } catch (e) {
        if (attached() && g === generation)
          msg("Read failed: " + (e.message || e));
      }
    }
    function members(names) {
      membersLine.textContent = "Members: " + (names || []).join(", ");
      member.dataset.members = (names || []).join(", ");
    }
    async function list() {
      try {
        const r = await api("list", {});
        if (!attached()) return r;
        const keep = current;
        select.replaceChildren();
        const o = document.createElement("option");
        o.value = "";
        o.textContent = "Shared board";
        select.appendChild(o);
        for (const b of r.boards || []) {
          const q = document.createElement("option");
          q.value = b.id;
          q.textContent = b.title;
          select.appendChild(q);
        }
        if (keep) select.value = keep;
        return r;
      } catch (e) {
        msg("List failed: " + (e.message || e));
      }
    }
    async function save() {
      if (!attached() || !current || !dirty || saving || blocked) return;
      clearTimeout(timer);
      saving = true;
      const g = generation,
        id = current,
        doc = clone(local),
        expected = version;
      let success = false;
      try {
        const r = await api("save", { id, version: expected, doc });
        if (!attached() || g !== generation || id !== current) return;
        setVersion(r.version);
        base = doc;
        if (JSON.stringify(doc) === JSON.stringify(local)) {
          dirty = false;
          msg("Saved");
        } else msg("Saved; newer local edits pending");
        success = true;
        loadHistory(id, g);
      } catch (e) {
        if (attached() && g === generation && id === current) {
          if (e.status === 409) {
            try {
              await read(id, true);
            } catch (_) {}
          } else {
            blocked = true;
            editor.inert = true;
            msg("Save failed: " + (e.message || e));
          }
        }
      } finally {
        saving = false;
        if (
          success &&
          attached() &&
          g === generation &&
          id === current &&
          dirty
        ) {
          clearTimeout(timer);
          timer = setTimeout(save, 500);
        }
      }
    }
    async function loadHistory(id, g) {
      try {
        const r = await api("history", { id });
        if (!attached() || g !== generation) return;
        history.replaceChildren();
        el("strong", "History", history);
        for (const c of (r.changes || []).slice(0, 5)) {
          const b = document.createElement("button");
          b.type = "button";
          b.textContent =
            "v" + c.version + " — " + (c.actor || "") + " — " + (c.point || "");
          b.onclick = async () => {
            try {
              const d = await api("read", { id, version: c.version });
              if (!attached() || g !== generation) return;
              const a = document.createElement("a"),
                blob = new Blob([JSON.stringify(d.doc, null, 2)], {
                  type: "application/json",
                });
              a.href = URL.createObjectURL(blob);
              a.download = "board-v" + c.version + ".json";
              a.click();
              setTimeout(() => URL.revokeObjectURL(a.href), 1000);
            } catch (e) {
              msg("History read failed: " + (e.message || e));
            }
          };
          history.appendChild(b);
        }
      } catch (e) {}
    }
    create.onclick = async () => {
      try {
        const r = await api("create", {
          title: title.value,
          doc: { nodes: [], edges: [], ink: [] },
        });
        if (!attached()) return;
        await list();
        select.value = r.id;
        select.onchange();
      } catch (e) {
        msg("Create failed: " + (e.message || e));
      }
    };
    select.onchange = () => {
      if ((dirty || saving) && !confirm("Discard unsaved board changes?")) {
        select.value = current || "";
        return;
      }
      generation++;
      clearTimeout(timer);
      timer = null;
      current = select.value || null;
      dirty = false;
      blocked = false;
      local = null;
      base = null;
      setVersion("");
      history.replaceChildren();
      editor.replaceChildren();
      if (current) read(current, false);
    };
    saveButton.onclick = () => {
      if (
        (dirty || saving) &&
        !confirm("Reload and discard your local changes?")
      )
        return;
      if (current) {
        generation++;
        clearTimeout(timer);
        timer = null;
        dirty = false;
        blocked = false;
        read(current, false);
      }
    };
    exportButton.onclick = () => {
      if (!local) return;
      const a = document.createElement("a"),
        u = URL.createObjectURL(
          new Blob([JSON.stringify(local, null, 2)], {
            type: "application/json",
          }),
        );
      a.href = u;
      a.download = "board-draft.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(u), 1000);
    };
    async function share(allow) {
      if (!current || !member.value) return;
      try {
        await api("share", { id: current, user: member.value, allow });
        msg(allow ? "Member granted" : "Member revoked");
      } catch (e) {
        msg("Share failed: " + (e.message || e));
      }
    }
    grant.onclick = () => share(true);
    revoke.onclick = () => share(false);
    host.appendChild(root);
    host.canLeave = () =>
      (!dirty && !saving) ||
      confirm("Leave and discard unsaved board changes?");
    list();
    poll = setInterval(async () => {
      if (!attached()) {
        clearInterval(poll);
        clearTimeout(timer);
        stopped = true;
        return;
      }
      const g = generation,
        id = current;
      const r = await list();
      if (id && r && g === generation && id === current && !dirty && !saving) {
        const b = (r.boards || []).find((x) => x.id === id);
        if (b && b.version !== undefined && b.version !== version)
          read(id, false);
      }
    }, 1000);
    return root;
  }
  window.ozmaBoards = ozmaBoards;
})();
