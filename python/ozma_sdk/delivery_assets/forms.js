window.ozmaForms = async (host, app, api) => {
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  const fields = Array.isArray(app.fields) ? app.fields : [];
  let records = [],
    editing = null,
    query = "",
    sort = fields[0]?.id || "id",
    ascending = true;
  host.replaceChildren();
  const root = el("main", undefined, "oz-forms");
  host.append(root);
  const head = el("header", undefined, "ozf-head"),
    title = el("h1", app.title || "Records");
  head.append(title);
  const add = el("button", "Add record", "ozf-primary");
  add.type = "button";
  add.disabled = true;
  head.append(add);
  root.append(head);
  const status = el("p", "", "ozf-status");
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  root.append(status);
  const layout = el("div", undefined, "ozf-layout"),
    panel = el("section", undefined, "ozf-panel"),
    list = el("section", undefined, "ozf-panel");
  layout.append(panel, list);
  root.append(layout);
  function inputFor(field, value) {
    let input;
    if (field.type === "choice" || field.type === "reference") {
      input = el("select");
      const blank = el("option", "Select…");
      blank.value = "";
      input.append(blank);
      const options =
        field.type === "choice"
          ? (field.options || []).map((v) => [v, v])
          : records.map((r) => [r.id, display(r)]);
      options.forEach(([v, label]) => {
        const o = el("option", label);
        o.value = v;
        input.append(o);
      });
    } else {
      input = el("input");
      input.type = ["text", "number", "date"].includes(field.type)
        ? field.type
        : "text";
      if (field.min !== undefined) input.min = field.min;
      if (field.max !== undefined) input.max = field.max;
    }
    input.value = value ?? "";
    if (field.type === "number") input.step = "any";
    if ((app.transitions || []).some((t) => t.field === field.id)) {
      input.value = value ?? field.options[0];
      input.disabled = true;
    }
    input.className = "ozf-input";
    if (field.required) input.required = true;
    return input;
  }
  function display(record) {
    const f = fields.find((x) => x.type === "text") || fields[0];
    return f ? String(record[f.id] ?? record.id) : String(record.id);
  }
  function value(record, field) {
    const v = record[field.id];
    if (field.type === "reference")
      return records.find((r) => r.id === v)
        ? display(records.find((r) => r.id === v))
        : v || "—";
    return v == null || v === "" ? "—" : String(v);
  }
  function renderForm(record) {
    editing = record || null;
    panel.replaceChildren();
    const h = el("h2", record ? "Edit record" : "New record");
    panel.append(h);
    const form = el("form");
    fields.forEach((f) => {
      const wrap = el("div", undefined, "ozf-field"),
        label = el("label", f.label || f.id);
      const control = inputFor(f, record?.[f.id]);
      label.htmlFor = `ozf-${f.id}`;
      control.id = `ozf-${f.id}`;
      wrap.append(label, control);
      form.append(wrap);
    });
    const actions = el("div", undefined, "ozf-actions"),
      save = el("button", "Save", "ozf-primary");
    save.type = "submit";
    const cancel = el("button", "Cancel", "ozf-secondary");
    cancel.type = "button";
    cancel.addEventListener("click", () => renderForm(null));
    actions.append(save, cancel);
    form.append(actions);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const next = record ? { ...record } : { id: crypto.randomUUID() };
      fields.forEach((f) => {
        const c = form.elements.namedItem(`ozf-${f.id}`);
        next[f.id] =
          c.value === ""
            ? null
            : f.type === "number"
              ? Number(c.value)
              : c.value;
      });
      save.disabled = true;
      status.textContent = "Saving…";
      try {
        const nextRecords = record
          ? records.map((r) => (r.id === record.id ? next : r))
          : [...records, next];
        if (await api.save(nextRecords)) {
          records = nextRecords;
          status.textContent = "Saved";
          renderForm(null);
          renderTable();
        } else
          status.textContent = "Save was not accepted. Refresh and try again.";
      } catch (err) {
        status.textContent = `Save failed: ${err.message || err}`;
      } finally {
        save.disabled = false;
      }
    });
    panel.append(form);
  }
  function renderTable() {
    list.replaceChildren();
    const tools = el("div", undefined, "ozf-tools"),
      search = el("input");
    search.type = "search";
    search.className = "ozf-input";
    search.placeholder = "Search records";
    search.setAttribute("aria-label", "Search records");
    search.value = query;
    search.addEventListener("input", () => {
      query = search.value;
      renderTable();
      const s = list.querySelector("input[type=search]");
      s.focus();
      s.setSelectionRange(query.length, query.length);
    });
    tools.append(search);
    list.append(tools);
    const table = el("table"),
      thead = el("thead"),
      hr = el("tr");
    [...fields].forEach((f) => {
      const th = el("th");
      const b = el("button", f.label || f.id, "ozf-sort");
      b.type = "button";
      b.setAttribute("aria-label", `Sort by ${f.label || f.id}`);
      b.addEventListener("click", () => {
        if (sort === f.id) ascending = !ascending;
        else {
          sort = f.id;
          ascending = true;
        }
        renderTable();
      });
      th.append(b);
      hr.append(th);
    });
    const op = el("th", "Actions");
    hr.append(op);
    thead.append(hr);
    table.append(thead);
    const body = el("tbody");
    let shown = records.filter(
      (r) =>
        !query ||
        fields.some((f) =>
          value(r, f).toLowerCase().includes(query.toLowerCase()),
        ),
    );
    shown.sort(
      (a, b) =>
        String(
          value(a, fields.find((f) => f.id === sort) || { id: "id" }),
        ).localeCompare(
          String(value(b, fields.find((f) => f.id === sort) || { id: "id" })),
          undefined,
          { numeric: true },
        ) * (ascending ? 1 : -1),
    );
    shown.forEach((r) => {
      const tr = el("tr");
      fields.forEach((f) => tr.append(el("td", value(r, f))));
      const td = el("td", undefined, "ozf-actions-cell");
      const edit = el("button", "Edit", "ozf-secondary");
      edit.type = "button";
      edit.addEventListener("click", () => renderForm(r));
      td.append(edit);
      (app.transitions || [])
        .filter((t) => r[t.field] === t.from)
        .forEach((t) => {
          const b = el("button", t.label, "ozf-secondary");
          b.type = "button";
          b.addEventListener("click", async () => {
            const updated = { ...r, [t.field]: t.to },
              all = records.map((x) => (x.id === r.id ? updated : x));
            try {
              status.textContent = "Saving…";
              if (await api.save(all)) {
                records = all;
                status.textContent = "Saved";
                renderForm(null);
                renderTable();
              } else status.textContent = "Transition was not accepted.";
            } catch (e) {
              status.textContent = `Save failed: ${e.message || e}`;
            }
          });
          td.append(b);
        });
      const remove = el("button", "Remove", "ozf-danger");
      remove.type = "button";
      remove.addEventListener("click", async () => {
        if (!window.confirm(`Remove ${display(r)}?`)) return;
        try {
          const all = records.filter((x) => x.id !== r.id);
          status.textContent = "Saving…";
          if (await api.save(all)) {
            records = all;
            status.textContent = "Removed";
            renderForm(null);
            renderTable();
          } else status.textContent = "Remove was not accepted.";
        } catch (e) {
          status.textContent = `Save failed: ${e.message || e}`;
        }
      });
      td.append(remove);
      tr.append(td);
      body.append(tr);
    });
    table.append(body);
    if (!shown.length) {
      const tr = el("tr"),
        td = el(
          "td",
          records.length ? "No matching records." : "No records yet.",
        );
      td.colSpan = fields.length + 1;
      tr.append(td);
      body.append(tr);
    }
    const scroll = el("div", undefined, "ozf-table-wrap");
    scroll.append(table);
    list.append(scroll);
  }
  add.addEventListener("click", () => renderForm(null));
  try {
    status.textContent = "Loading…";
    records = await api.load();
    if (!Array.isArray(records)) throw new Error("Expected records array");
    add.disabled = false;
    status.textContent = `${records.length} record${records.length === 1 ? "" : "s"}`;
    renderForm(null);
    renderTable();
  } catch (e) {
    status.textContent = `Could not load records: ${e.message || e}`;
  }
};
