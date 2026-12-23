const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const context = vm.createContext({});
vm.runInContext(
  fs.readFileSync(
    require("node:path").join(
      __dirname,
      "../python/ozma_sdk/delivery_assets/review.js",
    ),
    "utf8",
  ),
  context,
);
const review = context.ozmaReview;
const compare = context.ozmaCompare;
const source = { runs: [{ id: "r1", value: 1 }], other: { keep: true } };
const commented = review(source, {
  type: "comment",
  quote: "selected passage",
  text: "Check this",
});
assert.deepEqual(source, {
  runs: [{ id: "r1", value: 1 }],
  other: { keep: true },
});
assert.notEqual(commented, source);
assert.deepEqual(JSON.parse(JSON.stringify(commented.review.comments[0])), {
  id: 1,
  quote: "selected passage",
  text: "Check this",
  resolved: false,
});
const resolved = review(commented, { type: "resolve", id: 1 });
assert.equal(resolved.review.comments[0].resolved, true);
const changed = { ...resolved, runs: [{ id: "r2" }] };
const checkpoint = review(changed, { type: "checkpoint", name: "before" });
const restored = review(checkpoint, { type: "restore", id: 2 });
assert.deepEqual(JSON.parse(JSON.stringify(restored.runs)), [{ id: "r2" }]);
const checkpoint2 = review(
  { ...checkpoint, runs: [{ id: "r3" }] },
  { type: "checkpoint", name: "after" },
);
const restored2 = review(checkpoint2, { type: "restore", id: 3 });
assert.deepEqual(JSON.parse(JSON.stringify(restored2.runs)), [{ id: "r3" }]);
const restoredFirst = review(checkpoint2, { type: "restore", id: 2 });
assert.deepEqual(JSON.parse(JSON.stringify(restoredFirst.runs)), [
  { id: "r2" },
]);
assert.equal(restored2.review.comments[0].resolved, true);

const rejects = (data, event) =>
  assert.throws(() => review(data, event), /Invalid or oversized/);
rejects(source, { type: "comment", quote: "", text: "x" });
rejects(source, { type: "comment", quote: "q", text: "" });
rejects(source, { type: "comment", quote: "q".repeat(4097), text: "x" });
rejects(source, { type: "resolve", id: 999 });
rejects(source, { type: "restore", id: 999 });
rejects(source, { type: "unknown" });
const authored = review(source, {
  type: "comment",
  quote: "q",
  text: "first",
  author: "Ada",
});
assert.equal(authored.review.comments[0].author, "Ada");
const replied = review(authored, {
  type: "reply",
  id: 1,
  text: "response",
  author: "Lin",
});
assert.deepEqual(
  JSON.parse(JSON.stringify(replied.review.comments[0].replies)),
  [{ text: "response", author: "Lin" }],
);
rejects(resolved, { type: "reply", id: 1, text: "late", author: "Lin" });
const diffData = review(
  { runs: [{ value: "A😀oldZ" }] },
  { type: "checkpoint", name: "old" },
);
diffData.runs = [{ value: "A😀newZ" }];
assert.deepEqual(JSON.parse(JSON.stringify(compare(diffData, 1))), {
  before: "old",
  after: "new",
});
const unicode = review(
  { runs: [{ value: "😀" }] },
  { type: "checkpoint", name: "unicode" },
);
unicode.runs = [{ value: "😃" }];
assert.deepEqual(JSON.parse(JSON.stringify(compare(unicode, 1))), {
  before: "😀",
  after: "😃",
});
let versions = source;
for (let i = 0; i < 10; i++)
  versions = review(versions, { type: "checkpoint", name: `v${i}` });
rejects(versions, { type: "checkpoint", name: "too many" });
rejects(source, { type: "comment", quote: "q", text: "x".repeat(256 * 1024) });
console.log("review reducer checks passed");
