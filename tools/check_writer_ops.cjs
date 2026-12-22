const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

// DOM-free: the file must load and run in a bare vm context.
const bare = vm.createContext({});
vm.runInContext(
  fs.readFileSync(
    path.join(__dirname, "../python/ozma_sdk/delivery_assets/writer_ops.js"),
    "utf8",
  ),
  bare,
);
assert.equal(typeof bare.ozmaWriterEdit, "function");

require("../python/ozma_sdk/delivery_assets/writer_ops.js");
const edit = globalThis.ozmaWriterEdit;
assert.equal(typeof edit, "function");

const doc = (children) => ({ runs: [{ tag: "p", children }] });

// Font family: partial leaf is split, only the selection is wrapped.
let d = doc([{ text: "Hello world" }]);
let x = edit(d, { type: "font-family", start: 6, end: 11, value: "Georgia" });
assert.deepEqual(x.runs, [
  {
    tag: "p",
    children: [
      { text: "Hello " },
      { tag: "span", font: "Georgia", children: [{ text: "world" }] },
    ],
  },
]);
assert.deepEqual(d, doc([{ text: "Hello world" }])); // input untouched

// Font size across nested inline elements: partial leaves split in place.
d = doc([{ tag: "b", children: [{ text: "ab" }] }, { text: "cdef" }]);
x = edit(d, { type: "font-size", start: 1, end: 5, value: "24px" });
assert.deepEqual(x.runs, [
  {
    tag: "p",
    children: [
      {
        tag: "b",
        children: [
          { text: "a" },
          { tag: "span", size: "24px", children: [{ text: "b" }] },
        ],
      },
      {
        tag: "span",
        size: "24px",
        children: [{ text: "cde" }],
      },
      { text: "f" },
    ],
  },
]);

// Whole-leaf wrap, and wrapping inside an existing styled span.
x = edit(doc([{ tag: "span", font: "Arial", children: [{ text: "abcd" }] }]), {
  type: "font-size",
  start: 1,
  end: 3,
  value: "16px",
});
assert.deepEqual(x.runs[0].children, [
  {
    tag: "span",
    font: "Arial",
    children: [
      { text: "a" },
      { tag: "span", size: "16px", children: [{ text: "bc" }] },
      { text: "d" },
    ],
  },
]);

// UTF-16 offsets: the surrogate pair counts as two units.
x = edit(doc([{ text: "a\u{1F600}b" }]), {
  type: "font-family",
  start: 1,
  end: 3,
  value: "monospace",
});
assert.deepEqual(x.runs[0].children, [
  { text: "a" },
  { tag: "span", font: "monospace", children: [{ text: "\u{1F600}" }] },
  { text: "b" },
]);

// Align applies to every paragraph overlapped by the selection.
const two = () => ({
  runs: [
    { tag: "p", children: [{ text: "abcd" }] },
    { tag: "p", children: [{ text: "efgh" }] },
  ],
});
x = edit(two(), { type: "align-center", start: 2, end: 5 });
assert.equal(x.runs[0].align, "center");
assert.equal(x.runs[1].align, "center");
assert.deepEqual(x.runs[0].children, [{ text: "abcd" }]);

// Paragraph boundaries are exclusive: 0-4 touches only the first paragraph.
x = edit(two(), { type: "align-left", start: 0, end: 4 });
assert.equal(x.runs[0].align, "left");
assert.equal("align" in x.runs[1], false);
x = edit(two(), { type: "align-right", start: 4, end: 8 });
assert.equal("align" in x.runs[0], false);
assert.equal(x.runs[1].align, "right");

// Indent / outdent, including the 1-8 ceiling and removal below 1.
x = edit(
  { runs: [{ tag: "p", indent: "2", children: [{ text: "x" }] }] },
  {
    type: "indent-paragraph",
    start: 0,
    end: 1,
  },
);
assert.equal(x.runs[0].indent, "3");
x = edit(
  { runs: [{ tag: "p", indent: "8", children: [{ text: "x" }] }] },
  {
    type: "indent-paragraph",
    start: 0,
    end: 1,
  },
);
assert.equal(x.runs[0].indent, "8");
x = edit(
  { runs: [{ tag: "p", indent: "2", children: [{ text: "x" }] }] },
  {
    type: "outdent-paragraph",
    start: 0,
    end: 1,
  },
);
assert.equal(x.runs[0].indent, "1");
x = edit(
  { runs: [{ tag: "p", indent: "1", children: [{ text: "x" }] }] },
  {
    type: "outdent-paragraph",
    start: 0,
    end: 1,
  },
);
assert.equal("indent" in x.runs[0], false);
x = edit(doc([{ text: "x" }]), { type: "outdent-paragraph", start: 0, end: 1 });
assert.equal("indent" in x.runs[0], false);

// Root plain text is wrapped in a <p>; review and other fields are preserved.
const review = {
  comments: [{ id: 1, quote: "el", text: "note", resolved: false }],
  versions: [],
};
d = { text: "Hello", review };
x = edit(d, { type: "font-family", start: 1, end: 3, value: "Arial" });
assert.deepEqual(x, {
  runs: [
    {
      tag: "p",
      children: [
        { text: "H" },
        { tag: "span", font: "Arial", children: [{ text: "el" }] },
        { text: "lo" },
      ],
    },
  ],
  review,
});
assert.deepEqual(d, { text: "Hello", review });
x = edit({ text: "Hi", review }, { type: "align-right", start: 0, end: 2 });
assert.deepEqual(x.runs, [
  { tag: "p", align: "right", children: [{ text: "Hi" }] },
]);
assert.deepEqual(x.review, review);

// Detached: mutating the result must not affect the input.
const source = doc([{ text: "abcd" }]);
const result = edit(source, {
  type: "font-size",
  start: 0,
  end: 2,
  value: "12px",
});
result.runs[0].children[0].children[0].text = "ZZ";
assert.equal(source.runs[0].children[0].text, "abcd");
assert.notEqual(result.runs, source.runs);

// Strict bounds and allowlists.
const base = doc([{ text: "abcd" }]);
assert.throws(() =>
  edit(base, { type: "font-family", start: 0, end: 1, value: "Times" }),
);
assert.throws(() =>
  edit(base, { type: "font-family", start: 0, end: 1, value: "georgia" }),
);
assert.throws(() =>
  edit(base, { type: "font-size", start: 0, end: 1, value: "10px" }),
);
assert.throws(() =>
  edit(base, { type: "font-size", start: 0, end: 1, value: "24" }),
);
assert.throws(() => edit(base, { type: "font-size", start: 0, end: 1 }));
assert.throws(() => edit(base, { type: "bold", start: 0, end: 1 }), TypeError);
assert.throws(
  () => edit(base, { type: "align-left", start: -1, end: 1 }),
  RangeError,
);
assert.throws(
  () => edit(base, { type: "align-left", start: 0, end: 5 }),
  RangeError,
);
assert.throws(
  () => edit(base, { type: "align-left", start: 2, end: 1 }),
  RangeError,
);
assert.equal(
  edit(base, { type: "align-left", start: 1, end: 1 }).runs[0].align,
  "left",
);
assert.equal(
  edit({ runs: [{ text: "abc" }] }, { type: "align-center", start: 0, end: 0 })
    .runs[0].tag,
  "p",
);
assert.throws(() =>
  edit(base, { type: "font-size", start: 1, end: 1, value: "12px" }),
);
assert.throws(
  () => edit(base, { type: "align-left", start: 0.5, end: 1 }),
  RangeError,
);
assert.throws(() => edit(base, { type: "align-left", start: 0 }), RangeError);
assert.throws(
  () => edit({ runs: [] }, { type: "align-left", start: 0, end: 1 }),
  RangeError,
);
assert.throws(() => edit(null, { type: "align-left", start: 0, end: 1 }));
assert.throws(() => edit(base, null));
assert.throws(() =>
  edit({ runs: "nope" }, { type: "align-left", start: 0, end: 1 }),
);
assert.throws(() =>
  edit(
    { runs: [{ tag: "script", children: [] }] },
    { type: "align-left", start: 0, end: 0 },
  ),
);
assert.throws(() =>
  edit(
    { runs: [{ tag: "p", align: "justify", children: [{ text: "x" }] }] },
    {
      type: "align-left",
      start: 0,
      end: 1,
    },
  ),
);
assert.throws(() =>
  edit(
    { runs: [{ tag: "p", indent: "9", children: [{ text: "x" }] }] },
    {
      type: "align-left",
      start: 0,
      end: 1,
    },
  ),
);
assert.throws(() =>
  edit(
    { runs: [{ tag: "p", children: [{ text: "x" }, 42] }] },
    {
      type: "align-left",
      start: 0,
      end: 1,
    },
  ),
);

console.log("writer ops checks passed");
