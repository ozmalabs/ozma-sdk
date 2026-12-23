(() => {
  "use strict";
  const MAX_ROWS = 500,
    MAX_COLS = 100,
    MAX_STEPS = 100000,
    MAX_DEPTH = 100,
    MAX_FORMULA = 4096;
  const colName = (n) => {
    let s = "";
    for (n++; n; n = Math.floor((n - 1) / 26))
      s = String.fromCharCode(65 + ((n - 1) % 26)) + s;
    return s;
  };
  function ozmaSheets(container, data, change, bind) {
    if (!container || typeof change !== "function")
      throw new TypeError("container and change callback required");
    const source = Array.isArray(data?.cells)
      ? data.cells
          .slice(0, MAX_ROWS)
          .map((r) =>
            Array.isArray(r)
              ? r.slice(0, MAX_COLS).map((v) => String(v ?? ""))
              : [],
          )
      : [];
    let rows = Math.min(
        MAX_ROWS,
        Math.max(1, Number(data?.rows) || source.length || 20),
      ),
      cols = Math.min(
        MAX_COLS,
        Math.max(
          1,
          Number(data?.cols) || Math.max(12, ...source.map((r) => r.length)),
        ),
      );
    let cells = Array.from({ length: rows }, (_, r) =>
        Array.from({ length: cols }, (_, c) => source[r]?.[c] ?? ""),
      ),
      selected = [0, 0],
      memo = new Map(),
      steps = 0;
    const root = document.createElement("section");
    root.className = "ozma-sheet";
    root.setAttribute("aria-label", "Spreadsheet");
    container.replaceChildren(root);
    const toolbar = document.createElement("div");
    toolbar.className = "ozs-toolbar";
    const btn = (text, fn, id, selection) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = text;
      b.addEventListener("click", bind(id, fn, selection));
      toolbar.append(b);
    };
    const address = document.createElement("span");
    address.className = "ozs-address";
    const formula = document.createElement("input");
    formula.className = "ozs-formula";
    formula.setAttribute("aria-label", "Formula bar");
    const bar = document.createElement("div");
    bar.className = "ozs-formulabar";
    bar.append(address, formula);
    const viewport = document.createElement("div");
    viewport.className = "ozs-viewport";
    const table = document.createElement("table");
    table.className = "ozs-grid";
    table.setAttribute("role", "grid");
    viewport.append(table);
    const ref = (r, c) => colName(c) + (r + 1),
      raw = (r, c) => cells[r]?.[c] || "";
    function parseRef(s) {
      const m = /^([A-Z]+)(\d+)$/i.exec(s);
      if (!m) throw Error();
      let x = 0;
      for (const ch of m[1].toUpperCase()) x = x * 26 + ch.charCodeAt(0) - 64;
      const y = +m[2] - 1;
      if (y < 0 || y >= rows || x < 1 || x > cols) throw Error();
      return [y, x - 1];
    }
    function evaluate(r, c, stack = new Set(), depth = 0) {
      const key = r + "," + c;
      if (memo.has(key)) return memo.get(key);
      if (++steps > MAX_STEPS || depth > MAX_DEPTH) return "#ERROR!";
      const text = raw(r, c);
      if (!text.startsWith("=")) return text;
      if (text.includes("#REF!")) return "#REF!";
      if (text.length > MAX_FORMULA) return "#ERROR!";
      if (stack.has(key)) return "#CYCLE!";
      stack.add(key);
      try {
        let expr = text
          .slice(1)
          .replace(
            /\b(SUM|AVERAGE|MIN|MAX|COUNT)\(\s*([A-Z]+\d+)\s*:\s*([A-Z]+\d+)\s*\)/gi,
            (_, fn, a, b) => {
              const p = parseRef(a),
                q = parseRef(b),
                values = [];
              for (let y = Math.min(p[0], q[0]); y <= Math.max(p[0], q[0]); y++)
                for (
                  let x = Math.min(p[1], q[1]);
                  x <= Math.max(p[1], q[1]);
                  x++
                ) {
                  if (++steps > MAX_STEPS) throw Error();
                  const v = evaluate(y, x, stack, depth + 1);
                  if (v === "#CYCLE!")
                    throw Object.assign(Error(), { cycle: true });
                  if (v !== "" && Number.isFinite(Number(v)))
                    values.push(Number(v));
                }
              const op = fn.toUpperCase();
              if (op === "SUM")
                return String(values.reduce((a, b) => a + b, 0));
              if (op === "AVERAGE")
                return String(
                  values.length
                    ? values.reduce((a, b) => a + b, 0) / values.length
                    : 0,
                );
              if (op === "COUNT") return String(values.length);
              if (!values.length) return "0";
              return String(
                op === "MIN" ? Math.min(...values) : Math.max(...values),
              );
            },
          );
        expr = expr.replace(/\b([A-Z]+[1-9]\d*)\b/gi, (m) => {
          const [y, x] = parseRef(m),
            v = evaluate(y, x, stack, depth + 1);
          if (v === "#CYCLE!") throw Object.assign(Error(), { cycle: true });
          return v === "" ? "0" : String(Number(v));
        });
        if (!/^[\d\s()+*/.%-]+$/.test(expr)) return "#ERROR!";
        const t = expr.match(/\d+(?:\.\d+)?|[()+*/%-]|\s+/g);
        if (!t || t.join("") !== expr) return "#ERROR!";
        let i = 0;
        function atom() {
          while (/^\s+$/.test(t[i] || "")) i++;
          if (t[i] === "+" || t[i] === "-") {
            const op = t[i++];
            return op === "-" ? -atom() : atom();
          }
          if (t[i] === "(") {
            i++;
            let n = sum();
            while (/^\s+$/.test(t[i] || "")) i++;
            if (t[i++] !== ")") throw Error();
            return n;
          }
          let n = Number(t[i++]);
          if (!Number.isFinite(n)) throw Error();
          return n;
        }
        function product() {
          let n = atom();
          for (;;) {
            while (/^\s+$/.test(t[i] || "")) i++;
            const op = t[i];
            if (!["*", "/", "%"].includes(op)) return n;
            i++;
            const b = atom();
            if ((op === "/" || op === "%") && b === 0) throw Error();
            n = op === "*" ? n * b : op === "/" ? n / b : n % b;
          }
        }
        function sum() {
          let n = product();
          for (;;) {
            while (/^\s+$/.test(t[i] || "")) i++;
            const op = t[i];
            if (op !== "+" && op !== "-") return n;
            i++;
            const b = product();
            n = op === "+" ? n + b : n - b;
          }
        }
        let n = sum();
        while (/^\s+$/.test(t[i] || "")) i++;
        const out =
          i === t.length && Number.isFinite(n) ? String(n) : "#ERROR!";
        memo.set(key, out);
        return out;
      } catch (e) {
        const out = e.cycle ? "#CYCLE!" : "#ERROR!";
        memo.set(key, out);
        return out;
      } finally {
        stack.delete(key);
      }
    }
    function refresh() {
      memo.clear();
      steps = 0;
      table.querySelectorAll("td input").forEach((input, i) => {
        input.dirty = false;
        input.value = evaluate(Math.floor(i / cols), i % cols);
      });
      address.textContent = ref(...selected);
      formula.value = raw(...selected);
    }
    function commit(r, c, value) {
      if (raw(r, c) === value) return;
      cells[r][c] = value;
      change({
        version: 1,
        rows,
        cols,
        cells: cells.map((row) => row.slice()),
      });
      refresh();
    }
    function render() {
      memo.clear();
      steps = 0;
      table.replaceChildren();
      const head = document.createElement("tr"),
        corner = document.createElement("th");
      corner.scope = "col";
      head.append(corner);
      for (let c = 0; c < cols; c++) {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = colName(c);
        head.append(th);
      }
      table.append(head);
      for (let r = 0; r < rows; r++) {
        const tr = document.createElement("tr"),
          th = document.createElement("th");
        th.scope = "row";
        th.textContent = String(r + 1);
        tr.append(th);
        for (let c = 0; c < cols; c++) {
          const td = document.createElement("td"),
            input = document.createElement("input");
          input.value = evaluate(r, c);
          input.setAttribute("aria-label", "Cell " + ref(r, c));
          input.title = ref(r, c);
          if (selected[0] === r && selected[1] === c)
            input.classList.add("selected");
          input.addEventListener("focus", () => {
            range.value = "";
            selected = [r, c];
            address.textContent = ref(r, c);
            formula.value = raw(r, c);
            table
              .querySelectorAll(".selected")
              .forEach((x) => x.classList.remove("selected"));
            input.classList.add("selected");
          });
          input.dirty = false;
          input.addEventListener("input", () => {
            input.dirty = true;
          });
          input.addEventListener("change", () => {
            if (input.dirty) {
              input.dirty = false;
              commit(r, c, input.value);
            }
          });
          input.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              if (input.dirty) {
                input.dirty = false;
                commit(r, c, input.value);
              }
              table
                .querySelectorAll("td input")
                [Math.min(rows - 1, r + 1) * cols + c]?.focus();
            }
          });
          td.append(input);
          tr.append(td);
        }
        table.append(tr);
      }
      address.textContent = ref(...selected);
      formula.value = raw(...selected);
    }
    formula.addEventListener("change", () =>
      commit(...selected, formula.value),
    );
    const range = document.createElement("input");
    range.setAttribute("aria-label", "Cell range");
    range.placeholder = "A1:B3";
    range.size = 10;
    range.maxLength = 20;
    if (bind.supports("sum-range")) toolbar.append(range);
    const gridCommands = [
      ["insert-row", "Insert row above"],
      ["insert-column", "Insert column left"],
      ["delete-row", "Delete rows"],
      ["delete-column", "Delete columns"],
      ["sum-range", "Sum selected range"],
    ];
    function readSelection() {
      try {
        const parts = range.value.trim().split(":");
        if (parts.length > 2) throw Error();
        const [row, column] = range.value.trim()
          ? parseRef(parts[0])
          : selected;
        const [endRow, endColumn] =
          parts.length === 2 ? parseRef(parts[1]) : [row, column];
        if (endRow < row || endColumn < column) throw Error();
        return { row, column, endRow, endColumn };
      } catch {
        feedback.textContent = "Use an ordered range such as A1:B3.";
        return null;
      }
    }
    for (const [type, label] of gridCommands)
      if (bind.supports(type))
        btn(
          label,
          (selection) => {
            try {
              const { row, column } = selection;
              const result = window.ozmaGridEdit(
                { version: 1, rows, cols, cells },
                { type, ...selection },
              );
              rows = result.rows;
              cols = result.cols;
              cells = result.cells;
              selected = [Math.min(row, rows - 1), Math.min(column, cols - 1)];
              range.value = "";
              feedback.textContent = "";
              change({ ...result, cells: cells.map((r) => r.slice()) });
              render();
            } catch {
              feedback.textContent =
                "Check the range, sheet size and destination cell.";
            }
          },
          type,
          readSelection,
        );
    function applyContiguous(operation) {
      const [r, c] = selected;
      if (raw(r, c) !== "") return;
      const vertical = r > 0 && raw(r - 1, c) !== "";
      let start = vertical ? r : c;
      while (
        start > 0 &&
        (vertical ? raw(start - 1, c) : raw(r, start - 1)) !== ""
      )
        start--;
      if (start === (vertical ? r : c)) return;
      const range = vertical
        ? `${ref(start, c)}:${ref(r - 1, c)}`
        : `${ref(r, start)}:${ref(r, c - 1)}`;
      commit(r, c, `=${operation}(${range})`);
    }
    const contiguousOps = [
      ["Average", "AVERAGE", "average-contiguous"],
      ["Minimum", "MIN", "minimum-contiguous"],
      ["Maximum", "MAX", "maximum-contiguous"],
      ["Count", "COUNT", "count-contiguous"],
    ];
    for (const [label, operation, id] of contiguousOps) {
      if (typeof bind?.supports === "function" && bind.supports(id))
        btn(label, () => applyContiguous(operation), id);
    }
    btn(
      "AutoSum",
      () => applyContiguous("SUM"),
      "sum-contiguous-above-or-left",
    );
    btn(
      "+ Row",
      () => {
        if (rows >= MAX_ROWS) return;
        cells.push(Array(cols).fill(""));
        rows++;
        change({ version: 1, rows, cols, cells: cells.map((r) => r.slice()) });
        render();
      },
      "append-row",
    );
    btn(
      "+ Column",
      () => {
        if (cols >= MAX_COLS) return;
        cells.forEach((r) => r.push(""));
        cols++;
        change({ version: 1, rows, cols, cells: cells.map((r) => r.slice()) });
        render();
      },
      "append-column",
    );
    const upload = document.createElement("input");
    upload.type = "file";
    upload.hidden = true;
    const feedback = document.createElement("span");
    feedback.setAttribute("role", "alert");
    upload.accept = ".csv,text/csv";
    upload.setAttribute("aria-label", "Import CSV");
    upload.addEventListener("change", async () => {
      const f = upload.files?.[0];
      upload.value = "";
      feedback.textContent = "";
      if (!f) return;
      try {
        const parsed = parseCSV(await f.text());
        if (
          parsed.length > MAX_ROWS ||
          parsed.some((r) => r.length > MAX_COLS)
        ) {
          feedback.textContent =
            "CSV exceeds spreadsheet limits (500 rows, 100 columns)";
          return;
        }
        rows = Math.max(1, parsed.length);
        cols = Math.max(1, ...parsed.map((r) => r.length));
        selected = [0, 0];
        cells = Array.from({ length: rows }, (_, r) =>
          Array.from({ length: cols }, (_, c) => parsed[r]?.[c] || ""),
        );
        change({ version: 1, rows, cols, cells: cells.map((r) => r.slice()) });
        render();
      } catch (_) {
        feedback.textContent = "Unable to read CSV";
      }
    });
    btn("Import CSV", () => upload.click(), "replace-grid-from-csv");
    toolbar.append(upload, feedback);
    btn(
      "Export CSV",
      () => {
        const csv = cells
            .map((r) =>
              r
                .slice(0, cols)
                .map((v) => '"' + v.replace(/"/g, '""') + '"')
                .join(","),
            )
            .join("\r\n"),
          a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
        a.download = "spreadsheet.csv";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 0);
      },
      "download-csv",
    );
    function parseCSV(s) {
      const out = [];
      let row = [],
        v = "",
        q = false;
      for (let i = 0; i < s.length; i++) {
        const ch = s[i];
        if (q) {
          if (ch === '"' && s[i + 1] === '"') {
            v += '"';
            i++;
          } else if (ch === '"') q = false;
          else v += ch;
        } else if (ch === '"') q = true;
        else if (ch === ",") {
          row.push(v);
          v = "";
        } else if (ch === "\n" || ch === "\r") {
          if (ch === "\r" && s[i + 1] === "\n") i++;
          row.push(v);
          out.push(row);
          row = [];
          v = "";
        } else v += ch;
      }
      if (q) throw Error();
      if (v || row.length) {
        row.push(v);
        out.push(row);
      }
      return out;
    }
    root.append(toolbar, bar, viewport);
    render();
    return { element: root };
  }
  window.ozmaSheets = ozmaSheets;
})();
