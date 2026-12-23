// UTF-16 offsets over text leaves, independent of block rendering.
(() => {
  "use strict";
  function flatten(runs, depth = 0) {
    if (depth > 64 || !Array.isArray(runs))
      throw new TypeError("Invalid text tree");
    return runs
      .map((run) =>
        typeof run?.text === "string"
          ? run.text
          : flatten(run?.children || [], depth + 1),
      )
      .join("");
  }
  globalThis.ozmaReanchor = (previous, next) => {
    if (!previous?.suggestions?.length) return next;
    const before = flatten(previous.runs),
      after = flatten(next.runs);
    let start = 0,
      oldEnd = before.length,
      newEnd = after.length;
    while (start < oldEnd && start < newEnd && before[start] === after[start])
      start++;
    while (
      oldEnd > start &&
      newEnd > start &&
      before[oldEnd - 1] === after[newEnd - 1]
    ) {
      oldEnd--;
      newEnd--;
    }
    const shift = newEnd - oldEnd;
    const suggestions = previous.suggestions.map((item) => {
      if (item.status !== "pending") return { ...item };
      if (
        !Number.isInteger(item.start) ||
        !Number.isInteger(item.end) ||
        item.start < 0 ||
        item.end <= item.start ||
        item.end > before.length ||
        before.slice(item.start, item.end) !== item.quote
      )
        return { ...item, status: "stale" };
      if (item.end <= start) return { ...item };
      if (item.start >= oldEnd)
        return { ...item, start: item.start + shift, end: item.end + shift };
      return { ...item, status: "stale" };
    });
    return { ...next, suggestions };
  };
})();
