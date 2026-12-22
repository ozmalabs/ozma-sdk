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
    files.setAttribute("aria-label", "Switch document");
    status.setAttribute("role", "status");
    tools.setAttribute("role", "group");
    bar.append(files, status);
    wrap.append(bar, area);
    wrap.inert = true;
    host.append(wrap);
    let docs = [],
      current = -1,
      dirty = false,
      undo = [],
      redo = [],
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
    const mark = () => {
      dirty = true;
      status.textContent = "Unsaved changes";
      if (api.dirty) api.dirty();
    };
    const handlers = new Map();
    const action = (id, fn) => handlers.set(id, fn);
    const refresh = () => {
      files.replaceChildren();
      docs.forEach((d, i) => {
        const o = E("option", d.name);
        o.value = String(i);
        files.append(o);
      });
      if (current >= 0) files.value = String(current);
      else files.append(E("option", "No documents"));
      files.disabled = current < 0;
      files.title = docs[current]?.name || "No documents";
    };
    const clearHistory = () => {
      undo = [];
      redo = [];
    };
    const snapshot = () => {
      if (current >= 0) {
        undo.push(JSON.stringify(docs[current].data));
        if (undo.length > 50) undo.shift();
        redo = [];
      }
    };
    const paint = () => {
      area.replaceChildren();
      if (current < 0) {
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
        const data = docs[current].data;
        if (Array.isArray(data?.runs))
          for (const x of data.runs) {
            const n = build(x);
            if (n) paper.append(n);
          }
        else if (typeof data?.text === "string") paper.textContent = data.text;
        else paper.append(E("p"));
        paper.addEventListener("input", () => {
          snapshot();
          docs[current].data = {
            runs: Array.from(paper.childNodes).map(serialize).filter(Boolean),
          };
          mark();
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
        fn(box, docs[current].data ?? null, (data) => {
          if (!box.isConnected) return;
          snapshot();
          docs[current].data = data;
          mark();
        });
      else
        box.textContent = failed
          ? "Unable to edit because saved content failed to load."
          : title + " editor is unavailable.";
    };
    const open = (i) => {
      clearHistory();
      current = i;
      refresh();
      paint();
      status.textContent = dirty ? "Unsaved changes" : "Saved";
    };
    files.addEventListener("change", () => open(Number(files.value)));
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
        clearHistory();
        docs.push({ name: f.name.replace(/\.[^.]+$/, "") || "Imported", data });
        current = docs.length - 1;
        mark();
        refresh();
        paint();
      } catch (_) {
        status.textContent = "Import failed: invalid file";
      }
    });
    wrap.append(importer);
    action("new", () => {
      clearHistory();
      const names = new Set(docs.map((d) => d.name));
      let name = "Untitled";
      for (let i = 2; names.has(name); i++) name = `Untitled ${i}`;
      docs.push({ name, data: null });
      current = docs.length - 1;
      mark();
      refresh();
      paint();
      area.querySelector(".oz-paper")?.focus();
    });
    action("import", () => importer.click());
    action("commit", async () => {
      if (!ready || failed) return;
      status.classList.remove("oz-bad");
      const ok = await api.save(JSON.stringify({ files: docs }));
      if (ok) {
        dirty = false;
        status.textContent = "Saved";
      } else status.textContent = "Save failed or conflict — changes retained";
    });
    wrap.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        save.click();
      }
    });
    action("rename", () => {
      if (current < 0) return;
      const n = prompt("Document name", docs[current].name);
      if (n && n.trim()) {
        docs[current].name = n.trim();
        mark();
        refresh();
      }
    });
    action("delete", () => {
      if (current < 0) return;
      clearHistory();
      docs.splice(current, 1);
      current = docs.length ? Math.min(current, docs.length - 1) : -1;
      mark();
      refresh();
      paint();
    });
    const download = (text, type, extension) => {
      const blob = new Blob([text], { type }),
        a = E("a");
      a.href = URL.createObjectURL(blob);
      a.download = docs[current].name + extension;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    };
    action("export-json", () => {
      if (current < 0) return;
      download(
        JSON.stringify(docs[current].data ?? {}, null, 2),
        "application/json",
        ".json",
      );
    });
    if (kind === "writer")
      action("export-markdown", () => {
        if (current < 0) return;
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
        const data = docs[current].data;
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
    action("undo", () => {
      if (current < 0 || !undo.length) return;
      redo.push(JSON.stringify(docs[current].data));
      docs[current].data = JSON.parse(undo.pop());
      mark();
      paint();
    });
    action("redo", () => {
      if (current < 0 || !redo.length) return;
      undo.push(JSON.stringify(docs[current].data));
      docs[current].data = JSON.parse(redo.pop());
      mark();
      paint();
    });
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
        (cmd) =>
          current >= 0 && confirm(`${cmd.label} “${docs[current].name}”?`),
      );
    } catch {
      host.textContent = "Unsupported document controls.";
      return;
    }
    const save = buttons.get("commit");
    save.className = "oz-office-save";
    tools.addEventListener("mousedown", (e) => e.preventDefault());
    bar.append(panel, tools);
    let raw = null;
    try {
      raw = await api.load();
      if (raw) {
        const parsed = JSON.parse(raw);
        docs = Array.isArray(parsed.files) ? parsed.files : [];
      }
    } catch (e) {
      failed = true;
      status.textContent = "Load failed: " + e.message;
    }
    if (!raw) docs = [{ name: title + " document", data: null }];
    current = docs.length ? 0 : -1;
    wrap.inert = failed;
    ready = true;
    refresh();
    paint();
    if (!failed) status.textContent = "Saved";
  };
})();
