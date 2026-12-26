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
    "u",
    "s",
    "strike",
    "ul",
    "ol",
    "li",
    "span",
  ]);
  const alignments = new Set(["left", "center", "right"]);
  const fonts = new Set(["Arial", "Georgia", "monospace"]);
  const sizes = new Set(["12px", "16px", "24px", "32px"]);
  const serialize = (n) =>
    n.nodeType === Node.TEXT_NODE
      ? { text: n.nodeValue }
      : n.nodeType === Node.ELEMENT_NODE && allowed.has(n.tagName.toLowerCase())
        ? {
            tag: n.tagName.toLowerCase(),
            ...(alignments.has(n.dataset.align)
              ? { align: n.dataset.align }
              : {}),
            ...(fonts.has(n.dataset.font) ? { font: n.dataset.font } : {}),
            ...(sizes.has(n.dataset.size) ? { size: n.dataset.size } : {}),
            ...(/^[1-8]$/.test(n.dataset.indent || "")
              ? { indent: n.dataset.indent }
              : {}),
            children: Array.from(n.childNodes, serialize),
          }
        : null;
  const build = (x) => {
    if (typeof x?.text === "string") return document.createTextNode(x.text);
    if (!allowed.has(x?.tag)) return null;
    const n = E(x.tag);
    if (alignments.has(x.align)) {
      n.dataset.align = x.align;
      n.style.textAlign = x.align;
    }
    if (fonts.has(x.font)) {
      n.dataset.font = x.font;
      n.style.fontFamily = x.font;
    }
    if (sizes.has(x.size)) {
      n.dataset.size = x.size;
      n.style.fontSize = x.size;
    }
    if (/^[1-8]$/.test(String(x.indent || ""))) {
      n.dataset.indent = String(x.indent);
      n.style.marginInlineStart = `${Number(x.indent) * 2}em`;
    }
    for (const c of Array.isArray(x.children) ? x.children : []) {
      const child = build(c);
      if (child) n.append(child);
    }
    return n;
  };
  window.ozmaOffice = async (host, kind, api, previewText, replacement) => {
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
    let groups, operations;
    try {
      groups = textOnly ? [] : window.ozmaCommandBar.resolve(api.plan);
      if (!textOnly)
        operations = window.ozmaCommandBar.operations(api.plan, groups);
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
    let updateName;
    if (kind === "writer" && !textOnly) {
      const name = E("bdi", "", "oz-writer-name");
      name.hidden = true;
      bar.append(name);
      // A native select can clip its value even when scrollWidth fits.
      // Measure the current option alone, including native arrow and padding.
      updateName = () => {
        name.hidden = true;
        if (files.selectedIndex < 0 || files.disabled || !files.offsetWidth) return;
        const probe = files.cloneNode(false);
        probe.append(files.selectedOptions[0].cloneNode(true));
        probe.className = "oz-writer-measure";
        bar.append(probe);
        name.textContent = files.title;
        name.hidden = probe.offsetWidth <= files.getBoundingClientRect().width;
        probe.remove();
      };
      new ResizeObserver(updateName).observe(files);
    }
    if (!textOnly) bar.append(files);
    bar.append(status);
    wrap.append(bar, area);
    wrap.inert = true;
    host.append(wrap);
    const dispatch = window.createOzmaWorkspace();
    let view,
      decision = null,
      ready = false,
      failed = false;
    const title = api.plan.app.title;
    const selected = () => view.documents.find((d) => d.id === view.selected);
    const handlers = new Map();
    const action = (id, fn) => handlers.set(id, fn);
    let checkpointTimer,
      checkpointId = 0,
      blocked = false,
      stale = false,
      warning = "",
      durable = false;
    function showStatus() {
      // A blocked read or outstanding sender stops writes without proving a conflict.
      if (blocked) status.textContent = "Save unconfirmed";
      else if (view.failed && durable && !view.conflict)
        status.textContent = "Saved on this device — waiting to sync";
      else status.textContent = stale && !view.dirty ? "Older device copy" : view.status;
      status.classList.toggle(
        "oz-bad",
        view.failed && (!durable || view.conflict),
      );
    }
    async function checkpoint(phase) {
      clearTimeout(checkpointTimer);
      if (!wrap.isConnected) return false;
      if (!api.enabled) return true;
      const token = ++checkpointId;
      try {
        await api.checkpoint(
          dispatch({ type: "export" }).payload,
          view.dirty,
          view.conflict,
          phase,
        );
        // A newer edit does not invalidate the durable snapshot already reserved.
        if (token !== checkpointId) return phase === "send" && wrap.isConnected;
        durable = true;
        device.textContent = warning;
      } catch {
        if (token !== checkpointId) return false;
        durable = false;
        device.textContent =
          "Device copy unavailable. Check storage or other tabs.";
      }
      recovery.hidden = !view.failed && (durable || !view.dirty);
      showStatus();
      return durable;
    }
    const driver = window.ozmaSaveDriver(
      api,
      () => ready && !failed && !decision && wrap.isConnected,
      (e) => apply(e),
      checkpoint,
    );
    const { flush } = driver;
    const apply = (event) => {
      if (decision) decision.cancel();
      if (event.type !== "select") feedback.textContent = "";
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
      if (!replacement) driver.update(view);
      save.hidden = !view.failed || view.conflict;
      recovery.hidden = !view.failed && !(view.dirty && device.textContent && !durable);
      discard.hidden = !view.failed || blocked;
      save.disabled = view.ticket !== null;
      if (textOnly) {
        if (event.type === "load") paint();
        return view;
      }
      buttons.get("undo").disabled = !view.canUndo;
      buttons.get("redo").disabled = !view.canRedo;
      for (const b of wrap.querySelectorAll(
        '[data-action="undo"],[data-action="redo"]',
      ))
        b.disabled = buttons.get(b.dataset.action).disabled;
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
      updateName?.();
      if (event.type !== "rename") paint();
    };
    let savedRange;
    function rememberSelection() {
      const paper = area.querySelector(".oz-paper");
      const selection = window.getSelection();
      if (
        paper &&
        selection?.rangeCount &&
        paper.contains(selection.anchorNode) &&
        paper.contains(selection.focusNode)
      )
        savedRange = selection.getRangeAt(0).cloneRange();
    }
    wrap.addEventListener("pointerdown", rememberSelection, true);
    wrap.addEventListener("focusout", rememberSelection, true);
    const paint = () => {
      savedRange = null;
      const reviewPanel = wrap.querySelector(".oz-review");
      if (reviewPanel) {
        reviewPanel.hidden = true;
        reviewPanel.replaceChildren();
      }
      if (kind !== "writer") operations?.callbacks.clear();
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
        delete area.dataset.hasSurface;
        wrap.refreshLayout?.();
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
        // WebKitGTK clears the selection before focusout and reports reverse
        // Tab as key=Unidentified, code=Tab. Capture the current range (even
        // a collapsed caret) before native focus navigation.
        paper.addEventListener("keydown", (event) => {
          if (event.key !== "Tab" && event.code !== "Tab") return;
          savedRange = null;
          rememberSelection();
        });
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
            data: window.ozmaReanchor(view.data, {
              ...(view.data?.review ? { review: view.data.review } : {}),
              runs: Array.from(paper.childNodes).map(serialize).filter(Boolean),
            }),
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
        fn(
          box,
          view.data,
          (data) => {
            if (!box.isConnected) return;
            apply({ type: "edit", id, data });
          },
          operations.bind,
        );
      else
        box.textContent = failed
          ? "Unable to edit because saved content failed to load."
          : title + " editor is unavailable.";
      if (wrap.refreshLayout && !wrap.inert && !area.dataset.hasSurface)
        wrap.refreshLayout();
      area.dataset.hasSurface = "true";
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
      const editSelection = (command, value) => {
        const paper = area.querySelector(".oz-paper");
        if (!paper) return;
        rememberSelection();
        paper.focus();
        if (savedRange && paper.contains(savedRange.commonAncestorContainer)) {
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(savedRange);
        }
        document.execCommand(command, false, value);
      };
      function writerData() {
        const paper = area.querySelector(".oz-paper");
        return {
          runs: Array.from(paper.childNodes).map(serialize).filter(Boolean),
          ...(view.data?.review ? { review: view.data.review } : {}),
          ...(view.data?.suggestions
            ? { suggestions: view.data.suggestions }
            : {}),
        };
      }
      function offsets(paper) {
        rememberSelection();
        if (!savedRange || !paper.contains(savedRange.commonAncestorContainer))
          throw Error();
        const prefix = document.createRange();
        prefix.selectNodeContents(paper);
        prefix.setEnd(savedRange.startContainer, savedRange.startOffset);
        const start = prefix.toString().length;
        return { start, end: start + savedRange.toString().length };
      }
      function restoreRange({ start, end }) {
        const paper = area.querySelector(".oz-paper");
        const reader = document.createTreeWalker(paper, NodeFilter.SHOW_TEXT);
        const span = document.createRange();
        let at = 0,
          started = false;
        while (reader.nextNode()) {
          const node = reader.currentNode,
            limit = at + node.length;
          if (!started && start <= limit) {
            span.setStart(node, start - at);
            started = true;
          }
          if (end <= limit) {
            span.setEnd(node, end - at);
            paper.focus();
            const selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(span);
            savedRange = span.cloneRange();
            return;
          }
          at = limit;
        }
      }
      function transform(type, value) {
        try {
          const range = offsets(area.querySelector(".oz-paper"));
          const next = window.ozmaWriterEdit(writerData(), {
            type,
            ...range,
            ...(value === undefined ? {} : { value }),
          });
          apply({ type: "edit", id: view.selected, data: next });
          paint();
          restoreRange(range);
        } catch {
          report("Select a supported text range or paragraph.");
        }
      }
      for (const [id, command, value] of [
        ["bold", "bold"],
        ["italic", "italic"],
        ["heading", "formatBlock", "h2"],
        ["list", "insertUnorderedList"],
      ]) {
        action(id, () => editSelection(command, value));
      }
      const admitted = new Map();
      const reviewPanel = E("section", undefined, "oz-review");
      reviewPanel.hidden = true;
      area.before(reviewPanel);
      const report = (message) => {
        reviewPanel.hidden = false;
        reviewPanel.replaceChildren(E("p", message));
      };
      function review(event) {
        const paper = area.querySelector(".oz-paper");
        if (!paper) return;
        const data = writerData();
        let next;
        try {
          next = window.ozmaReview(data, event);
          if (event.type === "restore") next = window.ozmaReanchor(data, next);
        } catch {
          report("Review unavailable. Check the entry and document limits.");
          return;
        }
        apply({ type: "edit", id: view.selected, data: next });
        if (event.type === "restore") paint();
        inspect(
          ["comment", "resolve", "reply"].includes(event.type)
            ? "comments"
            : "versions",
        );
      }
      function inspect(key) {
        const comments = key === "comments";
        reviewPanel.hidden = false;
        const close = E("button", "Close");
        close.onclick = () => (reviewPanel.hidden = true);
        reviewPanel.replaceChildren(
          E("strong", comments ? "Comments" : "Named versions"),
          close,
        );
        const items = view.data?.review?.[key];
        if (!Array.isArray(items) || !items.length) {
          reviewPanel.append(E("p", "No entries"));
          return;
        }
        const selected = view.selected,
          base = JSON.stringify(view.data);
        for (const item of items.slice(0, 256)) {
          const row = E("div");
          row.append(
            E(
              "span",
              comments
                ? `“${item.quote}” — ${item.author || "Unattributed"}: ${item.text}`
                : item.name,
            ),
          );
          if (comments && Array.isArray(item.replies))
            for (const reply of item.replies.slice(0, 256))
              row.append(E("span", `${reply.author}: ${reply.text}`));
          const op = comments ? "reply" : "compare";
          if (admitted.has(op) && !item.resolved) {
            const more = E("button", comments ? "Reply" : "Compare");
            more.onclick = () => {
              if (
                selected !== view.selected ||
                base !== JSON.stringify(view.data)
              )
                return inspect(key);
              admitted.get(op)(item.id);
            };
            row.append(more);
          }
          if (comments && item.resolved) row.append(E("span", "Resolved"));
          else {
            const button = E("button", comments ? "Resolve" : "Restore");
            button.onclick = () => {
              if (
                selected !== view.selected ||
                base !== JSON.stringify(view.data)
              ) {
                inspect(key);
                return;
              }
              admitted.get(comments ? "resolve-comment" : "restore-version")?.(
                item.id,
              );
            };
            row.append(button);
          }
          reviewPanel.append(row);
        }
      }
      function showSuggestions() {
        reviewPanel.hidden = false;
        const close = E("button", "Close");
        close.onclick = () => (reviewPanel.hidden = true);
        reviewPanel.replaceChildren(E("strong", "Suggestions"), close);
        const base = JSON.stringify(view.data),
          selected = view.selected;
        const items = view.data?.suggestions;
        if (!Array.isArray(items) || !items.length) {
          reviewPanel.append(E("p", "No suggestions"));
          return;
        }
        for (const item of items.slice(0, 256)) {
          const row = E("div");
          row.append(
            E(
              "span",
              `${item.author}: “${item.quote}” → “${item.replacement}”`,
            ),
            E("span", item.status),
          );
          if (item.status === "pending")
            for (const key of ["accept", "reject"]) {
              const button = E("button", operations.specs.get(key).label);
              button.onclick = () => {
                if (
                  selected !== view.selected ||
                  base !== JSON.stringify(view.data)
                )
                  return showSuggestions();
                admitted.get(key)(item.id);
              };
              row.append(button);
            }
          reviewPanel.append(row);
        }
      }
      function suggest(event) {
        try {
          const next = window.ozmaSuggest(writerData(), event);
          apply({ type: "edit", id: view.selected, data: next });
          if (event.type === "accept") paint();
          showSuggestions();
        } catch {
          report(
            "Suggestion unavailable. Check the selected text and current document.",
          );
        }
      }
      const actions = {
        suggest: () => {
          let range;
          try {
            range = offsets(area.querySelector(".oz-paper"));
          } catch {
            return report("Select text to replace.");
          }
          if (range.start === range.end)
            return report("Select text to replace.");
          const replacement = prompt("Suggested replacement");
          if (replacement !== null)
            suggest({
              type: "suggest",
              ...range,
              replacement,
              author: api.plan.principal || "Guest",
            });
        },
        suggestions: showSuggestions,
        accept: (id) => suggest({ type: "accept", id }),
        reject: (id) => suggest({ type: "reject", id }),
        ...Object.fromEntries(
          [
            "align-left",
            "align-center",
            "align-right",
            "indent-paragraph",
            "outdent-paragraph",
          ].map((type) => [type, () => transform(type)]),
        ),
        "font-family": () => {
          const value = prompt("Font family (Arial, Georgia, or monospace)");
          if (fonts.has(value)) transform("font-family", value);
        },
        "font-size": () => {
          const value = prompt("Font size (12, 16, 24, or 32 px)");
          if (sizes.has(`${value}px`)) transform("font-size", `${value}px`);
        },
        "underline-selection": () => editSelection("underline"),
        "strike-selection": () => editSelection("strikeThrough"),
        "numbered-list": () => editSelection("insertOrderedList"),
        "clear-formatting": () => editSelection("removeFormat"),
        "comment-selection": () => {
          const quote = savedRange?.toString();
          if (!quote?.trim()) {
            report("Select text to comment on.");
            return;
          }
          const text = prompt("Comment");
          if (text?.trim())
            review({
              type: "comment",
              quote,
              text,
              author: api.plan.principal || "Guest",
            });
        },
        reply: (id) => {
          const text = prompt("Reply");
          if (text?.trim())
            review({
              type: "reply",
              id,
              text,
              author: api.plan.principal || "Guest",
            });
        },
        compare: (id) => {
          try {
            const { before, after } = window.ozmaCompare(view.data, id);
            reviewPanel.querySelector("pre")?.remove();
            reviewPanel.append(
              E("pre", `Earlier: ${before}\nCurrent: ${after}`),
            );
          } catch {
            report("Cannot compare this version.");
          }
        },
        "review-comments": () => inspect("comments"),
        "name-version": () => {
          const name = prompt("Version name");
          if (name?.trim()) review({ type: "checkpoint", name });
        },
        "version-history": () => inspect("versions"),
        "resolve-comment": (id) => review({ type: "resolve", id }),
        "restore-version": (id) => review({ type: "restore", id }),
      };
      for (const spec of operations.specs.values()) {
        if (!Object.hasOwn(actions, spec.operation)) continue;
        const callback = operations.bind(
          spec.operation,
          actions[spec.operation],
        );
        admitted.set(spec.operation, callback);
        if (spec.family === "context") continue;
        const button = E("button", spec.label);
        button.type = "button";
        button.onclick = callback;
        tools.append(button);
      }
      wrap.addEventListener("keydown", (event) => {
        if (
          !(event.ctrlKey || event.metaKey) ||
          !event.target.closest(".oz-paper")
        )
          return;
        const key = event.key.toLowerCase();
        const op =
          event.shiftKey && event.code === "Digit7"
            ? "numbered-list"
            : key === "u"
              ? "underline-selection"
              : event.altKey && key === "m"
                ? "comment-selection"
                : null;
        if (op && admitted.has(op)) {
          event.preventDefault();
          rememberSelection();
          admitted.get(op)();
        }
      });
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
    const recovery = E("button", "Download unsaved documents", "oz-recovery");
    const discard = E("button", textOnly ? "Discard changes…" : "Discard all changes…", "oz-recovery");
    const feedback = E("span", "", "oz-recovery");
    feedback.setAttribute("role", "status");
    const device = E("span", "", "oz-bad oz-recovery");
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
      blocked = false;
      warning = "";
      discard.hidden = !view.failed;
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
    function downloadRecovery(output) {
      let url;
      try {
        const a = E("a");
        url = URL.createObjectURL(new Blob([dispatch({ type: "export" }).payload], {
          type: textOnly ? "text/plain" : "application/json",
        }));
        a.href = url;
        a.download = `${kind}-recovery.${textOnly ? "txt" : "json"}`;
        a.click();
        const count = view.documents.length;
        const scope = textOnly ? "" : ` (${count} ${count === 1 ? "document" : "documents"})`;
        output.textContent = `Download requested. Check ${a.download}${scope} before closing or discarding changes.`;
      } catch {
        output.textContent = "Could not start the download. Keep this window open and try again.";
      } finally {
        if (url) setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    }
    recovery.onclick = () => downloadRecovery(feedback);
    discard.onclick = () => {
      if (!view.failed || driver.saving || decision || !ready) return;
      const snapshot = view;
      const retained = api.enabled;
      const controller = new AbortController();
      const dialog = E("dialog", undefined, "oz-discard");
      const heading = textOnly
        ? "Discard unsaved changes?"
        : "Discard all unsaved changes?";
      dialog.setAttribute("aria-label", heading);
      const names = E("ul");
      for (const doc of snapshot.documents) {
        const item = E("li", doc.name);
        if (doc.id === view.selected) item.setAttribute("aria-current", "true");
        names.append(item);
      }
      const cancel = E("button", "Cancel");
      cancel.autofocus = true;
      const download = E("button", recovery.textContent);
      const confirm = E("button", "Replace with server version");
      const message = E("p");
      message.setAttribute("role", "status");
      const downloadStatus = E("p", "", "oz-recovery");
      downloadStatus.setAttribute("role", "status");
      const actions = E("div");
      actions.append(cancel, download, confirm);
      const count = snapshot.documents.length;
      const scope = `${count} ${count === 1 ? "document" : "documents"}`;
      dialog.append(
        E("h2", heading),
        E("p", textOnly ? title : `This replaces the entire ${title} collection (${scope}), including changes to the document list.`),
        names,
        E("p", retained
          ? "The device copy will keep the server version. Download your unsaved changes first if you need them."
          : "Download your unsaved changes first if you need them."),
        message,
        downloadStatus,
        actions,
      );
      let committing = false;
      const current = () =>
        decision?.dialog === dialog && view === snapshot && wrap.isConnected &&
        dialog.open && api.enabled === retained && !driver.saving;
      const close = () => {
        controller.abort();
        decision = null;
        dialog.close();
        dialog.remove();
        if (!committing && wrap.isConnected) driver.update(dispatch({ type: "snapshot" }));
      };
      decision = { dialog, cancel: close };
      cancel.onclick = close;
      dialog.oncancel = (event) => {
        event.preventDefault();
        if (!committing) close();
      };
      download.onclick = () => downloadRecovery(downloadStatus);
      confirm.onclick = async () => {
        if (!current() || confirm.disabled) return;
        if (!navigator.onLine) {
          message.textContent = "Reconnect before discarding changes.";
          return;
        }
        confirm.disabled = true;
        message.textContent = "Checking the server version…";
        try {
          const owner = await api.replacement(controller.signal);
          if (!current()) return;
          // Render into a detached host. No second fetch after committing and
          // no change to the live editor or pending-save hook on load failure.
          const staging = E("div", undefined, "oz-suite");
          staging.dataset.layout = wrap.closest(".oz-suite")?.dataset.layout || "native";
          const next = await window.ozmaOffice(staging, kind, api, previewText, owner);
          if (!next || !current() || !navigator.onLine) throw new Error("Unavailable");
          await api.verifyReplacement(owner, controller.signal);
          if (!current() || !navigator.onLine) throw new Error("Stale replacement");
          committing = true;
          cancel.disabled = true;
          clearTimeout(checkpointTimer);
          checkpointId++;
          await api.acceptReplacement(owner, current);
          driver.cancel();
          close();
          wrap.replaceWith(next);
          next.querySelector("select:enabled, textarea, [contenteditable=true], button:enabled")?.focus();
        } catch {
          if (!current()) return;
          if (committing && retained && !durable) await checkpoint();
          committing = false;
          cancel.disabled = false;
          confirm.disabled = false;
          message.textContent = "Could not safely replace the collection. Your edits are still here. Check the connection and other tabs.";
          cancel.focus();
        }
      };
      wrap.append(dialog);
      dialog.showModal();
    };
    bar.append(recovery, discard, device, feedback);
    tools.addEventListener("mousedown", (e) => e.preventDefault());
    if (!textOnly) {
      const toggleTools = E(
        "button",
        tools.getAttribute("aria-label"),
        "oz-tools-toggle",
      );
      const toolCount = E("span");
      toolCount.setAttribute("aria-hidden", "true");
      toggleTools.append(toolCount);
      toggleTools.type = "button";
      toggleTools.setAttribute("aria-expanded", "false");
      toggleTools.onclick = () => {
        const open = toggleTools.getAttribute("aria-expanded") === "true";
        toggleTools.setAttribute("aria-expanded", String(!open));
        if (!open) tools.scrollTop = 0;
      };
      const dismissTools = (event) => {
        if (
          event.key === "Escape" &&
          toggleTools.offsetWidth &&
          toggleTools.getAttribute("aria-expanded") === "true"
        ) {
          event.preventDefault();
          toggleTools.setAttribute("aria-expanded", "false");
          toggleTools.focus();
        }
      };
      toggleTools.addEventListener("keydown", dismissTools);
      tools.addEventListener("keydown", dismissTools);
      // Both sides of a breakpoint can hide the focused control. Transfer
      // focus only when the browser has no destination and its peer is visible.
      toggleTools.addEventListener("blur", (event) => {
        if (!event.relatedTarget && !toggleTools.offsetWidth && tools.offsetWidth)
          tools.querySelector("button:enabled")?.focus();
      });
      tools.addEventListener("focusout", (event) => {
        if (!event.relatedTarget && !tools.offsetWidth && toggleTools.offsetWidth)
          toggleTools.focus();
      });
      bar.append(panel, toggleTools, tools);
      // All layouts share the same admitted commands and editor instance.
      const commandArea = E("div", undefined, "oz-command-area");
      bar.after(commandArea);
      const { family, specs, callbacks } = operations;
      const source = (id) =>
        buttons.get(id) || (callbacks.has(id) && specs.get(id));
      function layout() {
        if (operations.bind.supports("export-office")) {
          const run = operations.bind("export-office", () => {
            if (!view.selected) return;
            const fmt = kind === "writer" ? "docx" : "xlsx";
            try {
              download(
                ozmaOfficeExport(fmt, view.data),
                "application/octet-stream",
                "." + fmt,
              );
            } catch {
              status.textContent =
                "Cannot export this document as literal text.";
            }
          });
          let exportButton = commands.querySelector("[data-office-export]");
          if (!exportButton) {
            exportButton = E("button", specs.get("export-office").label);
            exportButton.dataset.officeExport = "true";
            commands.append(exportButton);
          }
          exportButton.onclick = run;
        }
        const mode = wrap.closest(".oz-suite")?.dataset.layout || "native";
        commandArea.replaceChildren();
        panel.open = false;
        panel.hidden = mode !== "native";
        tools.hidden = mode === "office";
        toggleTools.hidden = tools.hidden;
        toolCount.textContent = tools.childElementCount;
        for (const id of ["new", "import"]) {
          if (buttons.has(id)) buttons.get(id).hidden = mode !== "native";
        }
        if (mode === "native") return;
        const ribbon = mode === "office";
        const file = family("file").filter((id) => id !== "commit");
        const history = family("history"),
          font = family("font"),
          paragraph = family("paragraph");
        const contextual = [
          ["Insert", [...family("insert"), ...family("aggregate")]],
          ["Slide Show", family("present")],
          ["Grid", family("structure")],
          ["Slide", family("organize")],
          ["Arrange", family("arrange")],
          ["Review", family("review")],
          ["History", family("versions")],
        ].filter(([, ids]) => ids.length);
        const groups = ribbon
          ? [
              [
                "Home",
                [
                  ["History", history],
                  ["Font", font],
                  ["Paragraph", paragraph],
                  [
                    "Slides",
                    family("insert").filter(
                      (id) => specs.get(id).subject === "current-slide",
                    ),
                  ],
                  ["Editing", family("aggregate")],
                ],
              ],
              ...contextual.map(([name, ids]) => [name, [[name, ids]]]),
            ]
          : [
              ["Edit", history],
              ...contextual,
              ["Format", [...font, ...paragraph]],
            ];
        function addCommands(container, ids) {
          for (const id of ids) {
            const original = source(id);
            if (!original) continue;
            const button = E("button", specs.get(id).label);
            button.type = "button";
            button.dataset.action = id;
            button.disabled = original.disabled;
            button.onmousedown = (e) => e.preventDefault();
            button.onclick = () => {
              const target = source(id);
              if (!target || target.disabled || wrap.inert) return;
              if (buttons.has(id)) target.invokeCommand();
              else callbacks.get(id)?.();
            };
            container.append(button);
          }
        }
        const row = E("div", undefined, "oz-command-row");
        commandArea.append(row);
        function menu(label, ids) {
          const entry = disclosure(label);
          addCommands(entry.commands, ids);
          if (!entry.commands.childElementCount) return;
          if (label === "File") entry.commands.prepend(local);
          row.append(entry.panel);
        }
        menu("File", file);
        if (!ribbon) {
          for (const [name, ids] of groups) menu(name, ids);
          const finder = E("input", undefined, "oz-tool-finder");
          finder.type = "search";
          finder.placeholder = "Search menus (Alt+/)";
          finder.setAttribute("aria-label", "Search menus");
          const matches = E("div", undefined, "oz-tool-results");
          finder.oninput = () => {
            matches.replaceChildren();
            const query = finder.value.trim().toLowerCase();
            if (!query) return;
            const ids = [
              ...new Set([...file, ...groups.flatMap(([, ids]) => ids)]),
            ];
            addCommands(
              matches,
              ids.filter((id) =>
                specs.get(id).label.toLowerCase().includes(query),
              ),
            );
            if (!matches.childElementCount)
              matches.textContent = "No matching commands";
          };
          const clear = () => {
            finder.value = "";
            matches.replaceChildren();
          };
          finder.onkeydown = (e) => {
            if (e.key === "Escape") clear();
            if (
              e.key === "Enter" &&
              matches.querySelectorAll("button").length === 1
            )
              matches.querySelector("button").click();
          };
          matches.onclick = clear;
          row.append(finder);
          commandArea.append(matches);
          commandArea.append(toggleTools, tools);
          return;
        }
        const strip = E("div", undefined, "oz-ribbon");
        commandArea.append(strip);
        for (const [name, sections] of groups) {
          const tab = E("button", name);
          tab.type = "button";
          tab.setAttribute("aria-pressed", "false");
          tab.onclick = () => {
            strip.hidden = false;
            for (const sibling of row.querySelectorAll(":scope > button"))
              sibling.setAttribute("aria-pressed", String(sibling === tab));
            strip.replaceChildren();
            for (const [caption, ids] of sections) {
              const group = E("div", undefined, "oz-ribbon-group");
              addCommands(group, ids);
              if (!group.childElementCount) continue;
              group.append(E("span", caption));
              strip.append(group);
            }
          };
          row.append(tab);
          if (name === "Home") tab.click();
        }
      }
      function refreshLayout() {
        commands.prepend(local);
        bar.append(toggleTools, tools);
        layout();
      }
      wrap.addEventListener("ozma-layout", refreshLayout);
      wrap.addEventListener("keydown", (event) => {
        if (
          event.altKey &&
          event.key === "/" &&
          commandArea.querySelector("input")
        ) {
          event.preventDefault();
          commandArea.querySelector("input").focus();
        }
        const ribbon = commandArea.querySelector(".oz-ribbon");
        if (ribbon && event.ctrlKey && event.key === "F1") {
          event.preventDefault();
          ribbon.hidden = !ribbon.hidden;
        }
      });
      wrap.refreshLayout = refreshLayout;
    }
    try {
      const loaded = replacement ? { raw: replacement.value } : await api.load();
      if (replacement && kind === "writer" && loaded.raw) {
        // Validate even the documents that are not initially painted.
        for (const file of JSON.parse(loaded.raw).files)
          if (file.data !== null) window.ozmaValidateWriter(file.data);
      }
      durable = !!loaded.dirty;
      blocked = !!loaded.blocked;
      stale = !!loaded.stale;
      warning = loaded.warning || (stale ? "A newer server version was seen. Reopen online before editing." : "");
      device.textContent = warning;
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
    if (!failed) wrap.refreshLayout?.();
    replacement = null;
    if (!failed) return wrap;
  };
})();
