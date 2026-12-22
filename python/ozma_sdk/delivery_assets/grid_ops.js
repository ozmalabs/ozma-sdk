(function (root) {
  "use strict";
  function ozmaGridEdit(data, event) {
    if (!data || data.version !== 1 || !Array.isArray(data.cells))
      throw new TypeError("invalid grid data");
    const rows = data.rows,
      cols = data.cols;
    if (
      !Number.isInteger(rows) ||
      rows < 1 ||
      rows > 500 ||
      !Number.isInteger(cols) ||
      cols < 1 ||
      cols > 100 ||
      data.cells.length !== rows
    )
      throw new RangeError("grid dimensions out of bounds");
    const cells = data.cells.map((r) => {
      if (!Array.isArray(r) || r.length !== cols)
        throw new TypeError("invalid cells");
      return r.map((v) => {
        if (typeof v !== "string" || (v.startsWith("=") && v.length > 4096))
          throw Error("invalid cell");
        return v;
      });
    });
    const e = event || {},
      type = e.type;
    if (
      ![
        "insert-row",
        "insert-column",
        "delete-row",
        "delete-column",
        "sum-range",
      ].includes(type)
    )
      throw new TypeError("invalid operation");
    const coord = (v, max, name) => {
      if (!Number.isInteger(v) || v < 0 || v >= max)
        throw new RangeError("invalid " + name);
      return v;
    };
    const row = coord(e.row, rows, "row"),
      column = coord(e.column, cols, "column");
    const endRow =
        e.endRow === undefined ? row : coord(e.endRow, rows, "endRow"),
      endColumn =
        e.endColumn === undefined
          ? column
          : coord(e.endColumn, cols, "endColumn");
    if (endRow < row || endColumn < column)
      throw new RangeError("selection must be ordered");
    if (type === "sum-range") {
      if (endRow + 1 >= rows) throw new RangeError("no row below range");
      const target = endRow + 1;
      if (cells[target][column] !== "")
        throw new Error("sum destination is not empty");
      cells[target][column] =
        "=SUM(" +
        col(column) +
        (row + 1) +
        ":" +
        col(endColumn) +
        (endRow + 1) +
        ")";
      return { version: 1, rows, cols, cells };
    }
    const isRow = type.endsWith("row"),
      insert = type.startsWith("insert"),
      start = isRow ? row : column,
      finish = isRow ? endRow : endColumn,
      count = insert ? 1 : finish - start + 1,
      oldN = isRow ? rows : cols,
      newN = oldN + (insert ? 1 : -count),
      limit = isRow ? 500 : 100;
    if (newN < 1 || newN > limit)
      throw new RangeError("grid dimensions out of bounds");
    function point(letters, digits) {
      let c = 0;
      for (const ch of letters.toUpperCase())
        c = c * 26 + ch.charCodeAt(0) - 64;
      if (c > 100 || Number(digits) > 500)
        throw RangeError("reference outside grid limits");
      return [Number(digits) - 1, c - 1];
    }
    const axis = isRow ? 0 : 1;
    const shifted = (x) =>
      insert ? x + Number(x >= start) : x > finish ? x - count : x;
    const ref = ([r, c]) => (r >= 500 || c >= 100 ? "#REF!" : col(c) + (r + 1));
    function rewrite(value) {
      if (!value.startsWith("=")) return value;
      const result = value.replace(
        /\b([A-Z]+)([1-9]\d*)\b(?:\s*:\s*([A-Z]+)([1-9]\d*)\b)?/gi,
        (_, a, b, c, d) => {
          const first = point(a, b),
            last = c ? point(c, d) : first;
          const reverse = first[axis] > last[axis];
          let lo = Math.min(first[axis], last[axis]),
            hi = Math.max(first[axis], last[axis]);
          if (!insert) {
            if (lo >= start && lo <= finish) lo = finish + 1;
            if (hi >= start && hi <= finish) hi = start - 1;
            if (lo > hi) return "#REF!";
          }
          first[axis] = shifted(reverse ? hi : lo);
          last[axis] = shifted(reverse ? lo : hi);
          return ref(first) + (c ? ":" + ref(last) : "");
        },
      );
      if (result.length > 4096) throw RangeError("formula too large");
      return result;
    }
    if (isRow)
      cells.splice(
        start,
        insert ? 0 : count,
        ...(insert ? [Array(cols).fill("")] : []),
      );
    else
      for (const line of cells)
        line.splice(start, insert ? 0 : count, ...(insert ? [""] : []));
    const out = cells.map((line) => line.map(rewrite));
    return {
      version: 1,
      rows: isRow ? newN : rows,
      cols: isRow ? cols : newN,
      cells: out,
    };
  }
  function col(n) {
    let s = "";
    for (n++; n; n = Math.floor((n - 1) / 26))
      s = String.fromCharCode(65 + ((n - 1) % 26)) + s;
    return s;
  }
  root.ozmaGridEdit = ozmaGridEdit;
})(globalThis);
