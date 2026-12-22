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
  window.ozmaOffice = async (host, kind, api) => {
    host.replaceChildren();
    const wrap = E("section", undefined, "oz-office"),
      bar = E("div", undefined, "oz-office-bar"),
      tools = E("div", undefined, "oz-edit-tools"),
      files = E("select"),
      status = E("span", "Loading…", "oz-office-status"),
      area = E("div", undefined, "oz-office-workspace");
    let groups;
    try {
      groups = window.ozmaCommandBar.resolve(api.plan);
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
    bar.append(files, status);
    wrap.append(bar, area);
    wrap.inert = true;
    host.append(wrap);
    const dispatch = window.createOzmaWorkspace();
    let view,
      ready = false,
      failed = false;
    const title =
      {
        writer: "Writer",
        sheets: "Sheets",
        slides: "Slides",
        canvas: "Canvas",
        draw: "OzmaDraw",
      }[kind] || kind;
    const selected = () => view.documents.find((d) => d.id === view.selected);
    const handlers = new Map();
    const action = (id, fn) => handlers.set(id, fn);
    let timer, inFlight;
    async function flush() {
      if (!ready || failed || !wrap.isConnected) return false;
      clearTimeout(timer);
      while (view.dirty) {
        if (view.conflict) return false;
        if (!inFlight) {
          const { ticket, payload } = apply({ type: "save" });
          inFlight = api
            .save(payload)
            .catch(() => ({ ok: false }))
            .then((result) => {
              inFlight = null;
              apply({ type: "receipt", ticket, ...result });
              return result.ok;
            });
        }
        if (!(await inFlight)) return false;
        clearTimeout(timer);
      }
      return true;
    }
    const apply = (event) => {
      view = dispatch(event);
      status.textContent = view.status;
      status.classList.toggle("oz-bad", view.failed);
      clearTimeout(timer);
      if (view.saveAfter !== null) timer = setTimeout(flush, view.saveAfter);
      api.pending(view.dirty ? flush : null);
      save.hidden = !view.failed || view.conflict;
      recovery.hidden = !view.failed;
      discard.hidden = !view.failed;
      save.disabled = view.ticket !== null;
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
    action("commit", flush);
    wrap.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        flush();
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
      buttons = window.ozmaCommandBar.mount(
        groups,
        new Map([
          ["primary", bar],
          ["secondary", commands],
          ["editing", tools],
        ]),
        handlers,
        (cmd) => view.selected && confirm(`${cmd.label} “${selected().name}”?`),
      );
    } catch {
      host.textContent = "Unsupported document controls.";
      return;
    }
    const save = buttons.get("commit");
    save.hidden = true;
    save.setAttribute("aria-label", "Retry save");
    save.className = "oz-office-save";
    const recovery = E("button", "Download unsaved documents");
    const discard = E("button", "Discard and reload");
    recovery.hidden = discard.hidden = true;
    recovery.onclick = () => {
      const a = E("a");
      a.href = URL.createObjectURL(
        new Blob([dispatch({ type: "export" }).payload], {
          type: "application/json",
        }),
      );
      a.download = `${kind}-recovery.json`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    };
    discard.onclick = () => {
      if (
        !view.failed ||
        !confirm(
          "Discard all unsaved changes in this application and reload the server version?",
        )
      )
        return;
      clearTimeout(timer);
      api.pending(null);
      api.reload();
    };
    bar.append(recovery, discard);
    tools.addEventListener("mousedown", (e) => e.preventDefault());
    bar.append(panel, tools);
    try {
      const raw = await api.load();
      ready = true;
      apply({ type: "load", raw, title });
    } catch (e) {
      failed = true;
      status.textContent = "Load failed: " + e.message;
    }
    wrap.inert = failed;
  };
})();
