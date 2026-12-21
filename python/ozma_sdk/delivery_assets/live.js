(() => {
  "use strict";
  window.ozmaLivePanel = (host, api) => {
    const el = (tag, text) => {
      const n = document.createElement(tag);
      if (text !== undefined) n.textContent = text;
      return n;
    };
    const button = (label, fn) => {
      const n = el("button", label);
      n.type = "button";
      n.addEventListener("click", fn);
      return n;
    };
    const panel = el("details"),
      summary = el("summary", "Live resources"),
      status = el("p"),
      contents = el("div");
    panel.className = "ozlive";
    panel.open = true;
    panel.append(summary, button("Refresh live", refresh), status, contents);
    host.append(panel);
    let snapshot = null,
      busy = false,
      draft = null,
      draftVersion = null,
      draftGeneration = null,
      stale = false,
      requests = new Map(),
      annotations = new Map(),
      alive = true,
      sequence = 0;
    function say(s) {
      status.textContent = s;
    }
    async function refresh() {
      const request = ++sequence;
      try {
        const r = await api("live", {});
        if (!alive || request !== sequence) return;
        if (r?.available === false) {
          snapshot = null;
          render();
          say("Live resources unavailable");
          return;
        }
        snapshot = r;
        if (
          draft !== null &&
          (r.generation !== draftGeneration ||
            r.notes?.version !== draftVersion)
        )
          stale = true;
        render();
      } catch (e) {
        if (request === sequence) say(String(e?.message || e));
      }
    }
    function render() {
      contents.replaceChildren();
      if (!snapshot) return;
      const notes = snapshot.notes,
        noteBox = el("section");
      noteBox.append(
        el("h3", "Owner notes"),
        el("p", `Version: ${notes?.version ?? "unknown"}`),
      );
      if (draft !== null) {
        const ta = el("textarea"),
          preview = el("p");
        ta.setAttribute("aria-label", "Live notes");
        ta.value = draft;
        preview.textContent = draft || "(empty)";
        ta.addEventListener("input", () => {
          draft = ta.value;
          preview.textContent = draft || "(empty)";
        });
        noteBox.append(
          ta,
          el("h4", "Preview"),
          preview,
          el("h4", "Prior notes"),
          el("p", notes?.value ?? "No notes"),
        );
        if (stale)
          noteBox.append(
            el(
              "p",
              "Conflict: the live notes changed. Your draft has been retained.",
            ),
          );
        noteBox.append(
          button("Discard draft", () => {
            draft = null;
            stale = false;
            render();
          }),
        );
        if (snapshot.edit) {
          const apply = button("Apply notes", async () => {
            if (!confirm("Apply these live notes?")) return;
            await mutateNotes();
          });
          apply.disabled = stale || busy;
          noteBox.append(apply);
        }
        if (typeof window.ozmaProposals === "function")
          window.ozmaProposals(noteBox, {
            principal: snapshot.principal,
            revision: snapshot.revision,
            version: draftVersion,
            value: () => draft,
            onImport: (text) => {
              draft = text;
              render();
            },
          });
      } else {
        noteBox.append(el("p", notes?.value ?? "No notes"));
        if (notes)
          noteBox.append(
            button(snapshot.edit ? "Edit notes" : "Propose notes", () => {
              draft = notes?.value ?? "";
              draftVersion = notes?.version;
              draftGeneration = snapshot.generation;
              stale = false;
              render();
            }),
          );
      }
      contents.append(noteBox);
      const queue = el("div");
      queue.className = "ozlive-queue";
      for (const item of snapshot.items || []) {
        const box = el("article");
        box.append(
          el("h3", `OzmaQueue item ${item.id}`),
          el(
            "p",
            `State: ${item.status}; ${item.paused ? "paused" : "ready"}; version ${item.version}`,
          ),
        );
        const annotation = el("textarea");
        annotation.setAttribute("aria-label", `Annotation for ${item.id}`);
        annotation.value = annotations.get(item.id) || "";
        annotation.addEventListener("input", () =>
          annotations.set(item.id, annotation.value),
        );
        box.append(
          el("label", "Local annotation (not sent) "),
          annotation,
          button("Simulate", () =>
            say(
              `Sandbox: ${item.id} would be ${item.paused ? "paused" : "ready"}; no server call made.`,
            ),
          ),
        );
        if (snapshot.control)
          box.append(
            button(item.paused ? "Resume" : "Pause", async () => {
              if (
                !confirm(`${item.paused ? "Resume" : "Pause"} item ${item.id}?`)
              )
                return;
              await mutateItem(item);
            }),
          );
        queue.append(box);
      }
      contents.append(queue);
      panel.inert = busy;
    }
    async function mutateNotes() {
      if (busy || !snapshot?.edit || draft === null || stale) return;
      await mutate(
        "edit",
        { generation: draftGeneration, expected: draftVersion, value: draft },
        async (r) => {
          if (r?.point !== undefined) say(`Applied at point ${r.point}`);
          draft = null;
          await refresh();
        },
      );
    }
    async function mutateItem(item) {
      if (!snapshot?.control) return;
      await mutate(
        "control",
        {
          generation: snapshot.generation,
          epoch: item.epoch,
          id: item.id,
          paused: !item.paused,
          expected: item.paused,
        },
        async (r) => {
          if (r?.point !== undefined)
            say(`Control applied at point ${r.point}`);
          await refresh();
        },
      );
    }
    async function mutate(op, args, success) {
      if (busy) return;
      busy = true;
      sequence++;
      render();
      const key = JSON.stringify([op, args]);
      let id = requests.get(key);
      if (!id) {
        id = crypto.randomUUID();
        requests.set(key, id);
      }
      try {
        const r = await api(op, { ...args, request_id: id });
        requests.delete(key);
        if (r?.point !== undefined) say(`Applied at point ${r.point}`);
        await success(r);
      } catch (e) {
        say(
          `${op} unconfirmed: ${String(e?.message || e)}${e?.status === 409 ? (op === "control" ? " (conflict; refresh live before retrying)" : " (conflict; draft retained)") : ""}`,
        );
        if (op === "edit" && [403, 409].includes(e?.status)) stale = true;
      } finally {
        busy = false;
        render();
      }
    }
    refresh();
    const cleanup = () => {
      alive = false;
      sequence++;
      snapshot = null;
      draft = null;
      annotations.clear();
      contents.replaceChildren();
    };
    cleanup.canLeave = () =>
      draft === null || confirm("Discard unsaved live notes?");
    return cleanup;
  };
})();
