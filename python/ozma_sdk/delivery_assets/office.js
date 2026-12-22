(() => {
  "use strict";
  const E = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  function disclosure(label) {
    const panel = E("details", undefined, "oz-actions");
    const toggle = E("summary", label);
    const commands = E("div");
    panel.append(toggle, commands);
    const close = () => {
      panel.open = false;
      toggle.focus();
    };
    panel.addEventListener("keydown", (event) => {
      if (panel.open && event.key === "Escape") {
        event.stopPropagation();
        close();
      }
    });
    panel.addEventListener("focusout", (event) => {
      if (!panel.contains(event.relatedTarget)) panel.open = false;
    });
    commands.addEventListener(
      "click",
      (event) => {
        if (event.target.closest("button")) close();
      },
      true,
    );
    return { panel, commands };
  }
  const allowed = new Set([
    "h1",
    "h2",
    "h3",
    "p",
    "div",
    "br",
    "b",
    "i",
    "strong",
    "em",
    "ul",
    "ol",
    "li",
  ]);
  const serialize = (n) =>
    n.nodeType === Node.TEXT_NODE
      ? { text: n.nodeValue }
      : n.nodeType === Node.ELEMENT_NODE && allowed.has(n.tagName.toLowerCase())
        ? {
            tag: n.tagName.toLowerCase(),
            children: Array.from(n.childNodes, serialize),
          }
        : null;
  const build = (x) => {
    if (typeof x?.text === "string") return document.createTextNode(x.text);
    if (!allowed.has(x?.tag)) return null;
    const n = E(x.tag);
    for (const c of Array.isArray(x.children) ? x.children : []) {
      const child = build(c);
      if (child) n.append(child);
    }
    return n;
  };
  window.ozmaOffice = async (host, kind, api, previewText) => {
    const textOnly = !!previewText;
    if (!textOnly) host.replaceChildren();
    const wrap = E("section", undefined, "oz-office"),
      bar = E("div", undefined, "oz-office-bar"),
      tools = E("div", undefined, "oz-edit-tools"),
      files = E("select"),
      status = E(
        "span",
        "Loading…",
        textOnly ? "oz-save-status" : "oz-office-status",
      ),
      area = E("div", undefined, "oz-office-workspace");
    let groups;
    try {
      groups = textOnly ? [] : window.ozmaCommandBar.resolve(api.plan);
    } catch {
      host.textContent = "Unsupported document controls.";
      return;
    }
    const { panel, commands } = disclosure(
      groups.find((g) => g.id === "secondary")?.label,
    );
    const intent = api.plan.app.intent;
    const workspace = intent?.extensions?.["org.ozma.document-workspace/1"];
    if (
      workspace &&
      (workspace.save !== "commit" ||
        !intent.controls.some(
          (c) => c.id === workspace.picker && c.target === "document.select",
        ) ||
        api.plan.app.application.tasks["document.select"]?.updates !==
          "selection")
    ) {
      host.textContent = "Unsupported document workspace.";
      return;
    }
    files.setAttribute("aria-label", workspace?.label || "Switch document");
    status.setAttribute("role", "status");
    tools.setAttribute("role", "group");
    if (!textOnly) bar.append(files);
    bar.append(status);
    wrap.append(bar, area);
    wrap.inert = true;
    host.append(wrap);
    const dispatch = window.createOzmaWorkspace();
    let view,
      ready = false,
      failed = false;
    const title = api.plan.app.title;
    const selected = () => view.documents.find((d) => d.id === view.selected);
    const handlers = new Map();
    const action = (id, fn) => handlers.set(id, fn);
    let checkpointTimer,
      checkpointId = 0,
      durable = false;
    function showStatus() {
      status.textContent =
        view.failed && durable && !view.conflict
          ? "Saved on this device — waiting to sync"
          : view.status;
      status.classList.toggle(
        "oz-bad",
        view.failed && (!durable || view.conflict),
      );
    }
    async function checkpoint() {
      clearTimeout(checkpointTimer);
      if (!api.enabled || !wrap.isConnected) return;
      const token = ++checkpointId;
      try {
        await api.checkpoint(
          dispatch({ type: "export" }).payload,
          view.dirty,
          view.conflict,
        );
        if (token !== checkpointId) return;
        durable = true;
        device.textContent = "";
      } catch {
        if (token !== checkpointId) return;
        durable = false;
        device.textContent =
          "Device copy unavailable. Check storage or other tabs.";
      }
      showStatus();
    }
    const driver = window.ozmaSaveDriver(
      api,
      () => ready && !failed && wrap.isConnected,
      (e) => apply(e),
      checkpoint,
    );
    const { flush } = driver;
    const apply = (event) => {
      view = dispatch(event);
      if (
        api.enabled &&
        view.dirty &&
        !["load", "select", "save", "receipt"].includes(event.type)
      ) {
        durable = false;
        checkpointId++;
        clearTimeout(checkpointTimer);
        checkpointTimer = setTimeout(checkpoint, view.checkpointAfter);
      }
      showStatus();
      driver.update(view);
      save.hidden = !view.failed || view.conflict;
      recovery.hidden = !view.failed;
      discard.hidden = !view.failed;
      save.disabled = view.ticket !== null;
      if (textOnly) {
        if (event.type === "load") paint();
        return view;
      }
      buttons.get("undo").disabled = !view.canUndo;
      buttons.get("redo").disabled = !view.canRedo;
      if (["edit", "save", "receipt"].includes(event.type)) return view;
      files.replaceChildren();
      view.documents.forEach((d) => {
        const o = E("option", d.name);
        o.value = d.id;
        files.append(o);
      });
      if (view.selected) files.value = view.selected;
      else files.append(E("option", "No documents"));
      files.disabled = !view.selected;
      files.title = selected()?.name || "No documents";
      if (event.type !== "rename") paint();
    };
    const paint = () => {
      area.replaceChildren();
      const id = view.selected;
      if (textOnly) {
        const input = E("textarea", undefined, "oz-editor");
        input.setAttribute("aria-label", "Document text");
        input.value = view.data;
        const preview = E("div", undefined, "oz-preview");
        area.append(input, E("h3", "Preview", "oz-preview-title"), preview);
        previewText(preview, input.value);
        input.addEventListener("input", () => {
          previewText(preview, input.value);
          apply({ type: "edit", id, data: input.value });
        });
        return;
      }
      if (!id) {
        area.append(
          E("p", "Choose New to start a document or More to import one."),
        );
        return;
      }
      if (kind === "writer") {
        const paper = E("div", undefined, "oz-paper");
        paper.contentEditable = ready && !failed ? "true" : "false";
        paper.setAttribute("role", "textbox");
        paper.setAttribute("aria-label", "Document editor");
        paper.setAttribute("aria-multiline", "true");
        paper.addEventListener("paste", (e) => {
          e.preventDefault();
          document.execCommand(
            "insertText",
            false,
            e.clipboardData.getData("text/plain"),
          );
        });
        paper.addEventListener("drop", (e) => e.preventDefault());
        const data = view.data;
        if (Array.isArray(data?.runs))
          for (const x of data.runs) {
            const n = build(x);
            if (n) paper.append(n);
          }
        else if (typeof data?.text === "string") paper.textContent = data.text;
        else paper.append(E("p"));
        paper.addEventListener("input", () => {
          if (!paper.isConnected) return;
          apply({
            type: "edit",
            id,
            data: {
              runs: Array.from(paper.childNodes).map(serialize).filter(Boolean),
            },
          });
        });
        area.append(paper);
        return;
      }
      const box = E("div", undefined, "oz-office-widget");
      area.append(box);
      const fn =
        window[
          kind === "draw"
            ? "ozmaDraw"
            : kind === "sheets"
              ? "ozmaSheets"
              : kind === "slides"
                ? "ozmaSlides"
                : "ozmaCanvas"
        ];
      if (typeof fn === "function" && ready && !failed)
        fn(box, view.data, (data) => {
          if (!box.isConnected) return;
          apply({ type: "edit", id, data });
        });
      else
        box.textContent = failed
          ? "Unable to edit because saved content failed to load."
          : title + " editor is unavailable.";
    };
    files.addEventListener("change", () =>
      apply({ type: "select", id: files.value }),
    );
    const importer = E("input");
    importer.type = "file";
    importer.hidden = true;
    importer.accept = "application/json,.json,.md,.txt,.markdown";
    importer.setAttribute("aria-label", "Import document");
    importer.addEventListener("change", async () => {
      const f = importer.files[0];
      importer.value = "";
      if (!f) return;
      try {
        if (f.size > 1024 * 1024) throw new Error("Import too large");
        const text = await f.text();
        let data;
        if (/\.(md|markdown|txt)$/i.test(f.name)) {
          if (kind !== "writer")
            throw new Error("Text imports are only supported in Writer");
          data = { text: text };
        } else {
          const parsed = JSON.parse(text);
          data = parsed.files ? parsed.files[0].data : parsed;
        }
        if (wrap.isConnected)
          apply({
            type: "import",
            name: f.name.replace(/\.[^.]+$/, "") || "Imported",
            data,
          });
      } catch (_) {
        status.textContent = "Import failed: invalid file";
      }
    });
    wrap.append(importer);
    action("new", () => {
      apply({ type: "new" });
      area.querySelector(".oz-paper")?.focus();
    });
    action("import", () => importer.click());
    action("commit", () => flush("explicit"));
    wrap.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        flush(view.failed ? "explicit" : "shortcut");
      }
    });
    action("rename", () => {
      if (!view.selected) return;
      const name = prompt("Document name", selected().name);
      if (name?.trim()) apply({ type: "rename", id: view.selected, name });
    });
    action("delete", () => {
      if (view.selected)
        apply({ type: "delete", id: view.selected, confirmed: true });
    });
    const download = (text, type, extension) => {
      const blob = new Blob([text], { type }),
        a = E("a");
      a.href = URL.createObjectURL(blob);
      a.download = selected().name + extension;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    };
    action("export-json", () => {
      if (!view.selected) return;
      download(
        JSON.stringify(view.data ?? {}, null, 2),
        "application/json",
        ".json",
      );
    });
    if (kind === "writer")
      action("export-markdown", () => {
        if (!view.selected) return;
        const render = (x) => {
          if (typeof x?.text === "string") return x.text;
          const children = (x?.children || []).map(render).join("");
          switch (x?.tag) {
            case "b":
            case "strong":
              return "**" + children + "**";
            case "i":
            case "em":
              return "*" + children + "*";
            case "h1":
              return "# " + children + "\n";
            case "h2":
              return "## " + children + "\n";
            case "h3":
              return "### " + children + "\n";
            case "li":
              return "- " + children + "\n";
            case "p":
            case "div":
            case "ul":
            case "ol":
              return children + "\n";
            case "br":
              return "\n";
            default:
              return children;
          }
        };
        const data = view.data;
        const text =
          typeof data?.text === "string"
            ? data.text
            : (data?.runs || []).map(render).join("");
        download(text, "text/markdown", ".md");
      });
    if (kind === "writer") {
      for (const [id, command, value] of [
        ["bold", "bold"],
        ["italic", "italic"],
        ["heading", "formatBlock", "h2"],
        ["list", "insertUnorderedList"],
      ]) {
        action(id, () => {
          const paper = area.querySelector(".oz-paper");
          if (!paper) return;
          paper.focus();
          document.execCommand(command, false, value);
        });
      }
      action("print", () => window.print());
    }
    for (const type of ["undo", "redo"])
      action(type, () => apply({ type, id: view.selected }));
    let buttons;
    try {
      if (!textOnly)
        buttons = window.ozmaCommandBar.mount(
          groups,
          new Map([
            ["primary", bar],
            ["secondary", commands],
            ["editing", tools],
          ]),
          handlers,
          (cmd) =>
            view.selected && confirm(`${cmd.label} “${selected().name}”?`),
        );
    } catch {
      host.textContent = "Unsupported document controls.";
      return;
    }
    const save = textOnly ? E("button", "Retry save") : buttons.get("commit");
    if (textOnly) {
      save.onclick = () => flush("explicit");
      bar.append(save);
    }
    save.hidden = true;
    save.setAttribute("aria-label", "Retry save");
    save.className = "oz-office-save";
    const recovery = E("button", "Download unsaved documents");
    const discard = E("button", "Discard and reload");
    const device = E("span", "", "oz-bad");
    device.setAttribute("role", "status");
    const local = E("button");
    function localLabel() {
      local.textContent = api.enabled ? "Remove device copy" : "Keep offline";
      local.hidden = !api.available && !api.enabled;
    }
    async function removeLocal() {
      clearTimeout(checkpointTimer);
      checkpointId++;
      await api.remove();
      durable = false;
      device.textContent = "";
      localLabel();
      showStatus();
    }
    local.onclick = async () => {
      if (driver.saving || !ready) return;
      if (
        !confirm(
          api.enabled
            ? "Remove this application’s device copy? Unsynced edits will remain only in this window."
            : "Keep all documents in this application unencrypted in this browser profile? Anyone using the profile can access them offline.",
        )
      )
        return;
      wrap.inert = true;
      try {
        if (api.enabled) await removeLocal();
        else {
          await api.enable(dispatch({ type: "export" }).payload, view.dirty);
          localLabel();
          await checkpoint();
        }
      } catch {
        device.textContent =
          "Could not update device storage. Check other tabs and browser settings.";
      } finally {
        wrap.inert = false;
      }
    };
    if (textOnly) bar.append(local);
    else commands.prepend(local);
    recovery.hidden = discard.hidden = true;
    recovery.onclick = () => {
      const a = E("a");
      a.href = URL.createObjectURL(
        new Blob([dispatch({ type: "export" }).payload], {
          type: textOnly ? "text/plain" : "application/json",
        }),
      );
      a.download = `${kind}-recovery.${textOnly ? "txt" : "json"}`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    };
    discard.onclick = async () => {
      if (
        !view.failed ||
        !confirm(
          "Discard all unsaved changes in this application and reload the server version?",
        )
      )
        return;
      driver.cancel();
      if (!navigator.onLine) {
        device.textContent = "Reconnect before discarding changes.";
        return;
      }
      if (api.enabled) {
        try {
          await removeLocal();
        } catch {
          device.textContent =
            "Device copy changed in another tab. Reload to inspect it.";
          return;
        }
      }
      api.pending(null);
      api.reload();
    };
    bar.append(recovery, discard, device);
    tools.addEventListener("mousedown", (e) => e.preventDefault());
    if (!textOnly) bar.append(panel, tools);
    try {
      const loaded = await api.load();
      durable = !!loaded.dirty;
      localLabel();
      if (api.enabled && !api.available)
        device.textContent = "Device copy unavailable. Check other tabs.";
      ready = true;
      apply({
        type: "load",
        ...loaded,
        title,
        textOnly,
        slot: api.plan.workspace?.documentSlot,
        saveIntent: api.saveIntent,
      });
    } catch (e) {
      failed = true;
      status.textContent = "Load failed: " + e.message;
    }
    wrap.inert = failed;
  };
})();
