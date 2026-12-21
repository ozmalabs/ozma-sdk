(() => {
  "use strict";
  window.ozmaProjections = (host, api) => {
    let liveCleanup = null;
    let alive = true,
      sequence = 0,
      timer = null,
      current = null,
      edit = false;
    let activeSource = null,
      original = null,
      originalKind = null,
      loadedKey = null,
      etag = null;
    const el = (tag, text) => {
      const n = document.createElement(tag);
      if (text !== undefined) n.textContent = text;
      return n;
    };
    const button = (text, fn) => {
      const n = el("button", text);
      n.type = "button";
      n.addEventListener("click", fn);
      return n;
    };
    const root = el("section"),
      status = el("p"),
      area = el("div");
    root.classList.add("ozprojections");
    const say = (x) => {
      status.textContent = x;
    };
    const stopPolling = () => {
      clearInterval(timer);
      timer = null;
      poll.checked = false;
    };
    const leave = () =>
      (!edit || confirm("Discard unsaved changes?")) &&
      (!liveCleanup?.canLeave || liveCleanup.canLeave());
    host.canLeave = leave;
    const call = async (op, args) => {
      const seq = ++sequence;
      try {
        const r = await api(op, args);
        if (!alive || seq !== sequence) return null;
        return r;
      } catch (e) {
        if (alive && seq === sequence) say(String((e && e.message) || e));
        return null;
      }
    };
    const draw = (doc) => {
      area.replaceChildren();
      if (typeof window.ozmaDraw !== "function") {
        say("OzmaDraw unavailable");
        return;
      }
      window.ozmaDraw(area, doc, (next) => {
        current = next;
        edit = true;
        area.inert = false;
      });
    };
    const resource = async (key) => {
      if (!leave()) return;
      sequence++;
      activeSource = key;
      loadedKey = null;
      etag = null;
      original = null;
      originalKind = null;
      edit = false;
      area.inert = true;
      const r = await call(key, {});
      if (!r) return;
      current = r.doc;
      draw(r.doc);
      area.querySelector("button[aria-label='Fit drawing']")?.click();
      area.inert = true;
      say(`${r.source || key} — revision ${r.revision || "unknown"}`);
    };
    root.append(el("h1", "Ozma projections"), status);
    if (typeof window.ozmaLivePanel === "function")
      liveCleanup = window.ozmaLivePanel(root, api);
    for (const [label, key] of [
      ["Catalog", "catalog"],
      ["OzmaQueue", "queue"],
      ["Ozagia", "ozagia"],
    ])
      root.append(button(label, () => resource(key)));
    root.append(
      button("New resource", () => {
        if (!leave()) return;
        stopPolling();
        sequence++;
        activeSource = null;
        loadedKey = null;
        etag = null;
        original = null;
        originalKind = null;
        current = { nodes: [], edges: [], ink: [] };
        edit = true;
        area.inert = false;
        draw(current);
        say("Editing new local resource.");
      }),
      button("Edit copy", () => {
        if (!leave()) return;
        stopPolling();
        activeSource = null;
        loadedKey = null;
        etag = null;
        sequence++;
        area.inert = false;
        edit = true;
        if (current) draw(current);
        say("Editing local copy; no operational changes are sent.");
      }),
      button("Fit drawing", () => {
        const wasInert = area.inert;
        area.inert = false;
        area
          .querySelector(
            "button[aria-label='Fit drawing'],button[title='Fit drawing']",
          )
          ?.click();
        area.inert = wasInert;
      }),
      button("Refresh", () => activeSource && resource(activeSource)),
    );
    const poll = el("input");
    poll.type = "checkbox";
    const pollLabel = el("label", "Live polling ");
    pollLabel.append(poll);
    root.append(pollLabel);
    poll.addEventListener("change", () => {
      clearInterval(timer);
      timer = null;
      if (poll.checked)
        timer = setInterval(() => {
          if (document.contains(root) && activeSource) resource(activeSource);
          else stopPolling();
        }, 5000);
    });
    root.append(area);
    const file = el("input");
    file.type = "file";
    file.accept = "application/json,.json";
    root.append(el("label", "Import document "), file);
    file.addEventListener("change", async () => {
      if (!leave()) {
        file.value = "";
        return;
      }
      stopPolling();
      activeSource = null;
      loadedKey = null;
      etag = null;
      sequence++;
      area.inert = false;
      try {
        const f = file.files && file.files[0];
        if (!f) return;
        if (f.size > 1048576) throw Error("File exceeds 1 MiB");
        const d = JSON.parse(await f.text());
        if (
          !d ||
          typeof d !== "object" ||
          !Array.isArray(d.nodes) ||
          !Array.isArray(d.edges)
        )
          throw Error("Invalid OzmaDraw document");
        current = d;
        original = null;
        originalKind = null;
        edit = true;
        draw(d);
        say("Imported local document");
      } catch (e) {
        say(String(e.message || e));
      }
    });
    root.append(
      button("Export document", () => {
        if (!current) return say("Nothing to export");
        download(current, "ozmadraw.json");
      }),
    );
    const key = el("input");
    key.placeholder = "Resource key";
    key.setAttribute("aria-label", "Resource key");
    root.append(key, button("Load", loadDS), button("Publish", publish));
    const input = el("textarea");
    input.setAttribute("aria-label", "Ocelot JSON");
    root.append(
      el("h2", "Ocelot Graph / Seed JSON"),
      input,
      button("Import Graph", () => ocelot("graph")),
      button("Import Seed", () => ocelot("seed")),
      button("Export Graph", () => exportOcelot("graph")),
      button("Export Seed", () => exportOcelot("seed")),
    );
    async function loadDS() {
      if (!leave()) return;
      stopPolling();
      activeSource = null;
      loadedKey = null;
      etag = null;
      sequence++;
      area.inert = false;
      const k = key.value.trim();
      if (!k) return say("Resource key required");
      const r = await call("object", { key: k });
      if (!r) return;
      loadedKey = k;
      etag = r.etag;
      current = r.doc;
      const nativeSource = r.doc.nativeSource;
      original = nativeSource?.value ?? null;
      originalKind = nativeSource?.kind ?? null;
      edit = false;
      draw(r.doc);
      area.inert = false;
      say(`Loaded ${k} — revision ${r.revision || "unknown"}`);
    }
    async function publish() {
      const k = key.value.trim();
      if (!k || !current)
        return say("Load a resource or provide a key and document");
      const snapshot = current;
      const doc =
        original == null
          ? snapshot
          : {
              ...snapshot,
              nativeSource: { kind: originalKind, value: original },
            };
      const r = await call("publish", {
        key: k,
        doc,
        etag: k === loadedKey ? etag : null,
      });
      if (!r) return;
      loadedKey = k;
      etag = r.etag;
      if (current === snapshot) edit = false;
      say(`Published ${k} — revision ${r.revision || "unknown"}`);
    }
    async function ocelot(kind) {
      if (!leave()) return;
      stopPolling();
      activeSource = null;
      loadedKey = null;
      etag = null;
      sequence++;
      area.inert = false;
      try {
        const value = JSON.parse(input.value);
        const r = await call(kind, { value });
        if (r) {
          const doc = window.ozmaGraphIO.project(kind, r.value, r.revision);
          current = doc;
          original = r.value;
          originalKind = kind;
          edit = true;
          draw(doc);
          input.value = JSON.stringify(r.value, null, 2);
          say(`${kind} imported — revision ${r.revision}`);
        }
      } catch (e) {
        say(String(e.message || e));
      }
    }
    async function exportOcelot(kind) {
      try {
        if (!current) return say("Nothing to export");
        const value = window.ozmaGraphIO.materialize(
          kind,
          current,
          originalKind === kind ? original : null,
        );
        const r = await call(kind, { value });
        if (r) {
          input.value = JSON.stringify(r.value, null, 2);
          download(r.value, `ocelot-${kind}.json`);
          say(`${kind} validated and exported`);
        }
      } catch (e) {
        say(String(e.message || e));
      }
    }
    root.append(
      button("Validate workflow", async () => {
        if (!current) return say("Nothing to validate");
        const r = await call("workflow", { doc: current });
        if (r)
          say(
            `Workflow valid — order: ${JSON.stringify(r.order)} — digest: ${r.digest}`,
          );
      }),
    );
    function download(value, name) {
      const a = el("a");
      a.href = URL.createObjectURL(
        new Blob([JSON.stringify(value, null, 2)], {
          type: "application/json",
        }),
      );
      a.download = name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }
    host.replaceChildren(root);
    return () => {
      alive = false;
      ++sequence;
      clearInterval(timer);
      liveCleanup?.();
    };
  };
})();
