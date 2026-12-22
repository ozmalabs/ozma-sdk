const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const context = vm.createContext({});
vm.runInContext(
  fs.readFileSync(
    path.join(__dirname, "../python/ozma_sdk/delivery_assets/suggestions.js"),
    "utf8",
  ),
  context,
);
const suggest = context.ozmaSuggest;
assert.equal(typeof suggest, "function");

const flat = (runs) => {
  let out = "";
  const walk = (node) => {
    if (typeof node.text === "string") out += node.text;
    else for (const child of node.children || []) walk(child);
  };
  for (const node of runs) walk(node);
  return out;
};
const rejects = (data, event) =>
  assert.throws(() => suggest(data, event), /Invalid suggestion/);
const doc = () => ({
  runs: [
    {
      tag: "p",
      children: [
        { text: "Hello " },
        { tag: "b", children: [{ text: "world" }] },
      ],
    },
    { tag: "p", children: [{ text: " again." }] },
  ],
});

// Suggest: pending, derived quote, detached, input untouched.
const source = doc();
const snapshot = JSON.parse(JSON.stringify(source));
const suggested = suggest(source, {
  type: "suggest",
  start: 6,
  end: 11,
  replacement: "there",
  author: "Ada",
});
assert.deepEqual(source, snapshot);
assert.notEqual(suggested, source);
assert.notEqual(suggested.runs, source.runs);
assert.equal(flat(suggested.runs), "Hello world again.");
assert.deepEqual(JSON.parse(JSON.stringify(suggested.suggestions)), [
  {
    id: 1,
    start: 6,
    end: 11,
    quote: "world",
    replacement: "there",
    author: "Ada",
    status: "pending",
  },
]);

// Accept inside a formatted node preserves the <b> wrapper.
const accepted = suggest(suggested, { type: "accept", id: 1 });
assert.equal(flat(accepted.runs), "Hello there again.");
assert.deepEqual(JSON.parse(JSON.stringify(accepted.runs[0].children[1])), {
  tag: "b",
  children: [{ text: "there" }],
});
assert.equal(accepted.suggestions[0].status, "accepted");
assert.equal(suggested.suggestions[0].status, "pending");

// Accept spanning nodes: first intersecting node takes the replacement.
let spanning = suggest(doc(), {
  type: "suggest",
  start: 0,
  end: 11,
  replacement: "Hi",
  author: "Ada",
});
spanning = suggest(spanning, { type: "accept", id: 1 });
assert.equal(flat(spanning.runs), "Hi again.");
assert.deepEqual(JSON.parse(JSON.stringify(spanning.runs[0].children[0])), {
  text: "Hi",
});
assert.deepEqual(JSON.parse(JSON.stringify(spanning.runs[0].children[1])), {
  tag: "b",
  children: [{ text: "" }],
});

// Accept shifts later anchors, leaves earlier ones, marks overlaps stale.
let multi = suggest(doc(), {
  type: "suggest",
  start: 6,
  end: 11,
  replacement: "there, friend",
  author: "Ada",
});
multi = suggest(multi, {
  type: "suggest",
  start: 12,
  end: 17,
  replacement: "yet",
  author: "Lin",
});
multi = suggest(multi, {
  type: "suggest",
  start: 0,
  end: 5,
  replacement: "Hey",
  author: "Ada",
});
multi = suggest(multi, {
  type: "suggest",
  start: 8,
  end: 13,
  replacement: "x",
  author: "Ada",
});
multi = suggest(multi, { type: "accept", id: 1 });
assert.equal(flat(multi.runs), "Hello there, friend again.");
assert.equal(multi.suggestions[1].start, 20); // 12 + (13 - 5)
assert.equal(multi.suggestions[1].end, 25);
assert.equal(multi.suggestions[1].status, "pending");
assert.deepEqual(
  [
    multi.suggestions[2].start,
    multi.suggestions[2].end,
    multi.suggestions[2].status,
  ],
  [0, 5, "pending"],
);
assert.equal(multi.suggestions[3].status, "stale");
assert.deepEqual(
  [multi.suggestions[3].start, multi.suggestions[3].end],
  [8, 13],
);

// Reject: status only, text untouched; terminal suggestions cannot be re-decided.
const rejected = suggest(suggested, { type: "reject", id: 1 });
assert.equal(flat(rejected.runs), "Hello world again.");
assert.equal(rejected.suggestions[0].status, "rejected");
rejects(rejected, { type: "reject", id: 1 });
rejects(rejected, { type: "accept", id: 1 });
rejects(accepted, { type: "accept", id: 1 });
rejects(suggested, { type: "accept", id: 99 });
rejects(suggested, { type: "reject", id: 99 });

// Stale quote on accept throws and leaves the input untouched.
const tampered = JSON.parse(JSON.stringify(suggested));
tampered.runs[0].children[1].children[0].text = "universe";
const before = JSON.parse(JSON.stringify(tampered));
rejects(tampered, { type: "accept", id: 1 });
assert.deepEqual(tampered, before);

// UTF-16 offsets: an astral character counts as two code units.
const emoji = { runs: [{ text: "a😀b" }] };
let e = suggest(emoji, {
  type: "suggest",
  start: 1,
  end: 3,
  replacement: "😃",
  author: "Ada",
});
assert.equal(e.suggestions[0].quote, "😀");
e = suggest(e, {
  type: "suggest",
  start: 3,
  end: 4,
  replacement: "c",
  author: "Ada",
});
e = suggest(e, { type: "accept", id: 1 });
assert.equal(flat(e.runs), "a😃b");
assert.deepEqual([e.suggestions[1].start, e.suggestions[1].end], [3, 4]); // same length, no shift

// IDs are max + 1 and never reused after a decision.
let ids = suggest(suggested, { type: "reject", id: 1 });
ids = suggest(ids, {
  type: "suggest",
  start: 0,
  end: 5,
  replacement: "Hey",
  author: "Ada",
});
assert.equal(ids.suggestions[1].id, 2);
const seeded = {
  runs: [{ text: "hi" }],
  suggestions: [
    {
      id: 7,
      start: 0,
      end: 2,
      quote: "hi",
      replacement: "yo",
      author: "Ada",
      status: "pending",
    },
  ],
};
assert.equal(
  suggest(seeded, {
    type: "suggest",
    start: 0,
    end: 2,
    replacement: "hey",
    author: "Ada",
  }).suggestions[1].id,
  8,
);

// Deletion and insertion; single-line bound on replacements.
let deletion = suggest(doc(), {
  type: "suggest",
  start: 5,
  end: 6,
  replacement: "",
  author: "Ada",
});
deletion = suggest(deletion, { type: "accept", id: 1 });
assert.equal(flat(deletion.runs), "Helloworld again.");
let insertion = suggest(
  { runs: [{ text: "ac" }] },
  { type: "suggest", start: 1, end: 1, replacement: "b", author: "Ada" },
);
insertion = suggest(insertion, { type: "accept", id: 1 });
assert.equal(flat(insertion.runs), "abc");
rejects(doc(), {
  type: "suggest",
  start: 0,
  end: 5,
  replacement: "a\nb",
  author: "Ada",
});
rejects(doc(), {
  type: "suggest",
  start: 0,
  end: 5,
  replacement: "a\rb",
  author: "Ada",
});

// Validation and legacy text normalisation.
rejects(doc(), {
  type: "suggest",
  start: -1,
  end: 5,
  replacement: "x",
  author: "Ada",
});
rejects(doc(), {
  type: "suggest",
  start: 5,
  end: 4,
  replacement: "x",
  author: "Ada",
});
rejects(doc(), {
  type: "suggest",
  start: 0,
  end: 999,
  replacement: "x",
  author: "Ada",
});
rejects(doc(), {
  type: "suggest",
  start: 0,
  end: 5,
  replacement: "x",
  author: "  ",
});
rejects(doc(), {
  type: "suggest",
  start: 0.5,
  end: 5,
  replacement: "x",
  author: "Ada",
});
rejects(doc(), { type: "unknown", id: 1 });
rejects(
  { runs: [{ tag: "p", children: [{ text: 1 }] }] },
  { type: "suggest", start: 0, end: 1, replacement: "x", author: "Ada" },
);
let legacy = suggest(
  { text: "hello" },
  { type: "suggest", start: 0, end: 5, replacement: "hi", author: "Ada" },
);
legacy = suggest(legacy, { type: "accept", id: 1 });
assert.deepEqual(JSON.parse(JSON.stringify(legacy.runs)), [{ text: "hi" }]);

// No paragraph separators: offsets run straight across <p> boundaries.
let across = suggest(doc(), {
  type: "suggest",
  start: 11,
  end: 13,
  replacement: "!",
  author: "Ada",
});
assert.equal(across.suggestions[0].quote, " a");
across = suggest(across, { type: "accept", id: 1 });
assert.equal(flat(across.runs), "Hello world!gain.");

console.log("suggestions reducer checks passed");
