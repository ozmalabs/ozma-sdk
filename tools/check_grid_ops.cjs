const assert = require("node:assert/strict");
require("../python/ozma_sdk/delivery_assets/grid_ops.js");
const edit = globalThis.ozmaGridEdit;
const sheet = (rows, cols, cells = []) => ({
  version: 1,
  rows,
  cols,
  cells: Array.from({ length: rows }, (_, r) =>
    Array.from({ length: cols }, (_, c) => cells[r]?.[c] ?? ""),
  ),
});
let d = sheet(4, 4, [["=SUM(A1:A3)"]]);
let x = edit(d, { type: "insert-row", row: 1, column: 0 });
assert.equal(x.rows, 5);
assert.equal(x.cells[0][0], "=SUM(A1:A4)");
assert.equal(d.rows, 4);
x = edit(sheet(4, 3, [["=A2+B3"]]), { type: "delete-row", row: 1, column: 0 });
assert.equal(x.cells[0][0], "=#REF!+B2");
x = edit(sheet(5, 3, [["=SUM(A2:A5)"]]), {
  type: "delete-row",
  row: 2,
  column: 0,
});
assert.equal(x.cells[0][0], "=SUM(A2:A4)");
x = edit(sheet(4, 4), { type: "insert-column", row: 0, column: 1 });
assert.equal(x.cols, 5);
x = edit(sheet(5, 4), {
  type: "sum-range",
  row: 0,
  column: 0,
  endRow: 2,
  endColumn: 1,
});
assert.equal(x.cells[3][0], "=SUM(A1:B3)");
assert.throws(
  () =>
    edit(
      {
        version: 1,
        rows: 500,
        cols: 1,
        cells: Array(500)
          .fill(null)
          .map(() => [""]),
      },
      { type: "insert-row", row: 0, column: 0 },
    ),
  RangeError,
);
const sample = sheet(3, 3, [
  ["A1", "=SUM(B2:B3)", "=B3"],
  ["untouched", "1"],
  ["tail", "2"],
]);
const inserted = edit(sample, { type: "insert-column", row: 0, column: 1 });
assert.deepEqual(inserted.cells[0], ["A1", "", "=SUM(C2:C3)", "=C3"]);
assert.deepEqual(
  edit(inserted, { type: "delete-column", row: 0, column: 1 }),
  sample,
);
assert.deepEqual(
  edit(sample, { type: "delete-row", row: 1, column: 0 }).cells[0],
  ["A1", "=SUM(B2:B2)", "=B2"],
);
assert.deepEqual(
  edit(sample, { type: "insert-row", row: 1, column: 0 }).cells[3],
  sample.cells[2],
);
assert.throws(() =>
  edit(sheet(2, 1, [["=" + "A".repeat(400) + "1"]]), {
    type: "insert-row",
    row: 0,
    column: 0,
  }),
);
console.log("grid ops checks passed");
