/* Bounded, literal DOM view/editor for widget_models table, tree and document. */
globalThis.ozmaProgramModel = function (host, initial, commit, options) {
  let current;
  function render(model, preservedTableState) {
    function locate(field, selection) {
      const saved = options?.selection;
      if (
        !preservedTableState &&
        saved &&
        Object.keys(selection).every((k) => saved[k] === selection[k])
      )
        field.dataset.selected = "true";
      field.addEventListener("focus", () => {
        if (!root.isConnected || !root.contains(field)) return;
        for (const previous of root.querySelectorAll("[data-selected]"))
          delete previous.dataset.selected;
        field.dataset.selected = "true";
        if (options?.onSelection)
          Promise.resolve()
            .then(() => options.onSelection({ ...selection }, model.revision))
            .catch(() => {
              status.textContent = "Selection could not be saved.";
            });
      });
    }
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
      if (preservedTableState) Object.assign(preservedTableState, tableState);
      const next = render(result, tableState);
      active = false;
      current = next;
      root.replaceWith(next.element);
      return true;
    };
    let tableState = preservedTableState || {
      query: "",
      sortColumn: -1,
      sortDirection: 1,
    };
    const status = document.createElement("div");
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    const input = (label, value, onCommit) => {
      const el = document.createElement(
        value.includes("\n") ? "textarea" : "input",
      );
      el.maxLength = limits.text;
      el.value = value;
      el.setAttribute("aria-label", label);
      el.readOnly = !writable;
      el.addEventListener("change", async () => {
        if (
          !root.contains(el) ||
          stale() ||
          pending ||
          !writable ||
          el.value === value
        )
          return;
        if (!text(el.value)) {
          status.textContent =
            "Invalid value: text must be at most 4096 characters and contain no null characters.";
          el.value = value;
          return;
        }
        pending = true;
        root.inert = true;
        try {
          if (!(await onCommit(el.value))) {
            el.value = value;
            status.textContent = "Change denied or could not be saved.";
          } else current.status.textContent = "Change saved.";
        } catch {
          el.value = value;
          status.textContent = "Change denied or could not be saved.";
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
      const filterLabel = document.createElement("label");
      filterLabel.textContent = "Filter table";
      const filter = document.createElement("input");
      filter.type = "search";
      filter.value = tableState.query;
      filter.setAttribute("aria-label", "Filter table");
      filter.addEventListener("input", () => {
        tableState.query = filter.value;
        drawRows();
      });
      root.appendChild(filterLabel);
      filterLabel.appendChild(filter);
      const drawRows = () => {
        Array.from(hr.children).forEach((th, i) => {
          th.setAttribute(
            "aria-sort",
            i === tableState.sortColumn
              ? tableState.sortDirection === 1
                ? "ascending"
                : "descending"
              : "none",
          );
          th.firstChild.setAttribute(
            "aria-pressed",
            String(i === tableState.sortColumn),
          );
        });
        body.replaceChildren();
        const rows = base.rows.map((row, index) => ({ row, index }));
        if (tableState.sortColumn >= 0)
          rows.sort(
            (a, b) =>
              a.row[tableState.sortColumn].localeCompare(
                b.row[tableState.sortColumn],
              ) * tableState.sortDirection || a.index - b.index,
          );
        rows
          .filter(
            ({ row }) =>
              !tableState.query ||
              row.some((v) =>
                v
                  .toLocaleLowerCase()
                  .includes(tableState.query.toLocaleLowerCase()),
              ),
          )
          .forEach(({ row, index: r }) => {
            const tr = document.createElement("tr");
            row.forEach((value, c) => {
              const td = document.createElement("td");
              td.appendChild(
                input(`${base.columns[c]} row ${r + 1}`, value, (v) => {
                  if (!text(v)) return false;
                  return send({
                    revision: base.revision,
                    op: "cell",
                    row: r,
                    column: c,
                    before: value,
                    value: v,
                  });
                }),
              );
              locate(td.firstChild, { row: r, column: c });
              if (options?.columns && !options.columns.includes(c))
                td.firstChild.readOnly = true;
              tr.appendChild(td);
            });
            body.appendChild(tr);
          });
      };
      base.columns.forEach((c, ci) => {
        const th = document.createElement("th");
        const sort = document.createElement("button");
        sort.type = "button";
        sort.textContent = c;
        sort.setAttribute("aria-label", `Sort by ${c}`);
        sort.setAttribute("aria-pressed", "false");
        sort.addEventListener("click", () => {
          if (tableState.sortColumn === ci) tableState.sortDirection *= -1;
          else {
            tableState.sortColumn = ci;
            tableState.sortDirection = 1;
          }
          hr.querySelectorAll("button").forEach((b, i) =>
            b.setAttribute("aria-pressed", String(i === ci)),
          );
          drawRows();
        });
        th.appendChild(sort);
        hr.appendChild(th);
      });
      head.appendChild(hr);
      table.appendChild(head);
      const body = document.createElement("tbody");
      drawRows();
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
          locate(li.firstChild, { id: n.id });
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
            locate(field, { paragraph: pi, run: ri });
            para.appendChild(field);
          } else {
            span.tabIndex = 0;
            locate(span, { paragraph: pi, run: ri });
            para.appendChild(span);
          }
        });
        root.appendChild(para);
      });
    }
    root.appendChild(status);
    host.appendChild(root);
    return {
      element: root,
      status,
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
