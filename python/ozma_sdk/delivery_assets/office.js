(() => {
  "use strict";
  const E = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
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
      files = E("select"),
      status = E("span", "Loading…", "oz-office-status"),
      area = E("div", undefined, "oz-office-workspace");
    files.setAttribute("aria-label", "Open file");
    wrap.append(bar, status, files, area);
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
    const action = (label, fn) => {
      const b = E("button", label);
      b.type = "button";
      b.addEventListener("click", fn);
      bar.append(b);
      return b;
    };
    const refresh = () => {
      files.replaceChildren();
      docs.forEach((d, i) => {
        const o = E("option", d.name);
        o.value = String(i);
        files.append(o);
      });
      if (current >= 0) files.value = String(current);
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
      if (current < 0) return;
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
    importer.accept = "application/json,.json,.md,.txt,.markdown";
    importer.setAttribute("aria-label", "Import document");
    importer.addEventListener("change", async () => {
      const f = importer.files[0];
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
    bar.append(importer);
    action("New", () => {
      clearHistory();
      docs.push({ name: "Untitled", data: null });
      current = docs.length - 1;
      mark();
      refresh();
      paint();
    });
    action("Open", () => importer.click());
    action("Save", async () => {
      if (!ready || failed) return;
      const ok = await api.save(JSON.stringify({ files: docs }));
      if (ok) {
        dirty = false;
        status.textContent = "Saved";
      } else status.textContent = "Save failed or conflict — changes retained";
    });
    action("Rename", () => {
      if (current < 0) return;
      const n = prompt("File name", docs[current].name);
      if (n && n.trim()) {
        docs[current].name = n.trim();
        mark();
        refresh();
      }
    });
    action("Delete", () => {
      if (current < 0 || !confirm("Delete this file?")) return;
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
    action("Export JSON", () => {
      if (current < 0) return;
      download(
        JSON.stringify(docs[current].data ?? {}, null, 2),
        "application/json",
        ".json",
      );
    });
    if (kind === "writer")
      action("Export Markdown", () => {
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
              return "# " + children + "\\n";
            case "h2":
              return "## " + children + "\\n";
            case "h3":
              return "### " + children + "\\n";
            case "li":
              return "- " + children + "\\n";
            case "p":
            case "div":
            case "ul":
            case "ol":
              return children + "\\n";
            case "br":
              return "\\n";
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
      action("Bold", () => document.execCommand("bold"));
      action("Italic", () => document.execCommand("italic"));
      action("Heading", () => document.execCommand("formatBlock", false, "h2"));
      action("List", () => document.execCommand("insertUnorderedList"));
      action("Print (unmanaged)", () => window.print());
    }
    action("Undo", () => {
      if (current < 0 || !undo.length) return;
      redo.push(JSON.stringify(docs[current].data));
      docs[current].data = JSON.parse(undo.pop());
      mark();
      paint();
    });
    action("Redo", () => {
      if (current < 0 || !redo.length) return;
      undo.push(JSON.stringify(docs[current].data));
      docs[current].data = JSON.parse(redo.pop());
      mark();
      paint();
    });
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
