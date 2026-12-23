/* Bounded, literal DOM view/editor for widget_models table, tree and document. */
globalThis.ozmaProgramModel = function (host, initial, commit, options) {
  let current;
  function render(model) {
    const limits = {
      items: 512,
      depth: 24,
      text: 4096,
      runs: 2048,
      cells: 2048,
    };
    const writable = !!(options && options.editable === true);
    const root = document.createElement("section");
    root.setAttribute("aria-label", "Program model");
    const clone = (x) => JSON.parse(JSON.stringify(x));
    const text = (x) =>
      typeof x === "string" && x.length <= limits.text && !x.includes("\0");
    const validRevision = (n) =>
      Number.isSafeInteger(n) && n >= 0 && n < Number.MAX_SAFE_INTEGER;
    if (
      !host ||
      typeof host.appendChild !== "function" ||
      !model ||
      !validRevision(model.revision)
    )
      throw new TypeError("invalid host or model");
    if (writable && typeof commit !== "function")
      throw new TypeError("editable mode requires commit");
    const base = clone(model);
    if (base.type === "table") {
      if (
        !Array.isArray(base.columns) ||
        !base.columns.length ||
        base.columns.length > 128 ||
        base.columns.some((x) => !text(x)) ||
        !Array.isArray(base.rows) ||
        base.rows.length > limits.items ||
        base.columns.length * (base.rows.length + 1) > limits.cells ||
        base.rows.some(
          (row) =>
            !Array.isArray(row) ||
            row.length !== base.columns.length ||
            row.some((x) => !text(x)),
        )
      )
        throw new TypeError("invalid table");
    } else if (base.type === "tree") {
      if (!Array.isArray(base.nodes)) throw new TypeError("invalid tree");
      const ids = new Set();
      let count = 0;
      const check = (nodes, depth) => {
        if (depth > limits.depth) throw new TypeError("tree too deep");
        nodes.forEach((n) => {
          if (
            ++count > limits.items ||
            !n ||
            !text(n.id) ||
            !n.id ||
            ids.has(n.id) ||
            !text(n.label) ||
            !Array.isArray(n.children)
          )
            throw new TypeError("invalid tree node");
          ids.add(n.id);
          check(n.children, depth + 1);
        });
      };
      check(base.nodes, 1);
    } else if (base.type === "document") {
      if (
        !Array.isArray(base.paragraphs) ||
        base.paragraphs.length > limits.items
      )
        throw new TypeError("invalid document");
      let count = 0;
      base.paragraphs.forEach((p) => {
        if (
          !Array.isArray(p) ||
          p.length > limits.items ||
          (count += p.length) > limits.runs
        )
          throw new TypeError("invalid paragraph");
        p.forEach((r) => {
          if (
            !r ||
            !text(r.text) ||
            (r.bold !== undefined && typeof r.bold !== "boolean") ||
            (r.italic !== undefined && typeof r.italic !== "boolean") ||
            Object.keys(r).some((k) => !["text", "bold", "italic"].includes(k))
          )
            throw new TypeError("invalid run");
        });
      });
    } else throw new TypeError("unsupported model type");
    let active = true;
    let pending = false;
    const stale = () =>
      !active || !root.isConnected || host.isConnected === false;
    const send = async (proposal) => {
      if (
        !writable ||
        stale() ||
        model.revision !== base.revision ||
        proposal.revision !== base.revision
      )
        return false;
      let result;
      try {
        result = await commit(clone(proposal));
      } catch (_) {
        return false;
      }
      if (result === false || stale() || model.revision !== base.revision)
        return false;
      if (
        !result ||
        result.revision !== base.revision + 1 ||
        result.type !== base.type
      )
        return false;
      const next = render(result);
      active = false;
      current = next;
      root.replaceWith(next.element);
      return true;
    };
    const input = (label, value, onCommit) => {
      const el = document.createElement(
        value.includes("\n") ? "textarea" : "input",
      );
      el.maxLength = limits.text;
      el.value = value;
      el.setAttribute("aria-label", label);
      el.readOnly = !writable;
      el.addEventListener("change", async () => {
        if (stale() || pending || !writable || el.value === value) return;
        pending = true;
        root.inert = true;
        try {
          if (!(await onCommit(el.value))) el.value = value;
        } catch {
          el.value = value;
        } finally {
          pending = false;
          root.inert = false;
        }
      });
      return el;
    };
    if (base.type === "table") {
      const table = document.createElement("table"),
        head = document.createElement("thead"),
        hr = document.createElement("tr");
      base.columns.forEach((c) => {
        const th = document.createElement("th");
        th.textContent = c;
        hr.appendChild(th);
      });
      head.appendChild(hr);
      table.appendChild(head);
      const body = document.createElement("tbody");
      base.rows.forEach((row, r) => {
        const tr = document.createElement("tr");
        row.forEach((value, c) => {
          const td = document.createElement("td");
          td.appendChild(
            input(`${base.columns[c]} row ${r + 1}`, value, (v) =>
              send({
                revision: base.revision,
                op: "cell",
                row: r,
                column: c,
                before: value,
                value: v,
              }),
            ),
          );
          tr.appendChild(td);
        });
        body.appendChild(tr);
      });
      table.appendChild(body);
      root.appendChild(table);
    } else if (base.type === "tree") {
      const list = document.createElement("ul");
      const add = (items, parent) =>
        items.forEach((n) => {
          const li = document.createElement("li");
          li.appendChild(
            input(n.id, n.label, (v) =>
              send({
                revision: base.revision,
                op: "rename",
                id: n.id,
                before: n.label,
                value: v,
              }),
            ),
          );
          parent.appendChild(li);
          if (n.children.length) {
            const ul = document.createElement("ul");
            li.appendChild(ul);
            add(n.children, ul);
          }
        });
      add(base.nodes, list);
      root.appendChild(list);
    } else {
      base.paragraphs.forEach((p, pi) => {
        const para = document.createElement("p");
        p.forEach((run, ri) => {
          const span = document.createElement("span");
          span.textContent = run.text;
          span.style.fontWeight = run.bold ? "bold" : "normal";
          span.style.fontStyle = run.italic ? "italic" : "normal";
          if (writable) {
            const field = input(
              `Paragraph ${pi + 1} run ${ri + 1}`,
              run.text,
              (v) =>
                send({
                  revision: base.revision,
                  op: "replace_run",
                  paragraph: pi,
                  run: ri,
                  before: clone(run),
                  value: { ...run, text: v },
                }),
            );
            para.appendChild(field);
          } else para.appendChild(span);
        });
        root.appendChild(para);
      });
    }
    host.appendChild(root);
    return {
      element: root,
      dispose() {
        active = false;
        root.remove();
      },
      getModel() {
        return clone(base);
      },
    };
  }
  current = render(initial);
  return {
    get element() {
      return current.element;
    },
    dispose() {
      current.dispose();
    },
    getModel() {
      return current.getModel();
    },
  };
};
