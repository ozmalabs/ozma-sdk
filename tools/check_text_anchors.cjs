const assert = require("node:assert/strict");
require("../python/ozma_sdk/delivery_assets/text_anchors.js");
const doc = (text) => ({ runs: [{ tag: "p", children: [{ text }] }] });
const before = {
  ...doc("aβc"),
  suggestions: [{ id: 1, start: 1, end: 2, quote: "β", status: "pending" }],
};
const shifted = ozmaReanchor(before, doc("😀aβc"));
assert.equal(shifted.suggestions[0].start, 3);
assert.equal(
  ozmaReanchor(shifted, doc("😀azc")).suggestions[0].status,
  "stale",
);
assert.deepEqual(
  ozmaReanchor(before, doc("aβc!")).suggestions,
  before.suggestions,
);
assert.equal(before.suggestions[0].start, 1);
