(() => {
  "use strict";

  const MAX_REVIEW_BYTES = 256 * 1024;
  const MAX_QUOTE = 4096;
  const MAX_TEXT = 8192;
  const MAX_NAME = 128;
  const MAX_VERSIONS = 10;
  const MAX_REPLIES = 256;

  const utf8Length = (value) => {
    let bytes = 0;
    for (const char of value) {
      const cp = char.codePointAt(0);
      bytes += cp <= 0x7f ? 1 : cp <= 0x7ff ? 2 : cp <= 0xffff ? 3 : 4;
    }
    return bytes;
  };

  const copy = (value) => {
    if (value === undefined) return undefined;
    return JSON.parse(JSON.stringify(value));
  };
  const fail = () => {
    throw new TypeError("Invalid or oversized review event");
  };
  const str = (value, max, allowEmpty = false) =>
    typeof value === "string" &&
    value.length <= max &&
    (allowEmpty || value.trim().length > 0);

  globalThis.ozmaReview = (data, event) => {
    if (
      !data ||
      typeof data !== "object" ||
      Array.isArray(data) ||
      !event ||
      typeof event !== "object" ||
      Array.isArray(event)
    )
      fail();
    const out = copy(data);
    if (!out.review) out.review = { comments: [], versions: [] };
    const review = out.review;
    if (
      !review ||
      typeof review !== "object" ||
      Array.isArray(review) ||
      !Array.isArray(review.comments) ||
      !Array.isArray(review.versions)
    )
      fail();
    let nextId = 1;
    const ids = new Set();
    if (review.comments.length > 256 || review.versions.length > MAX_VERSIONS)
      fail();
    for (const c of review.comments)
      if (
        !str(c?.quote, MAX_QUOTE) ||
        !str(c.text, MAX_TEXT) ||
        (c.author !== undefined && !str(c.author, MAX_NAME)) ||
        (c.replies !== undefined &&
          (!Array.isArray(c.replies) || c.replies.length > MAX_REPLIES)) ||
        (c.replies || []).some(
          (r) => !r || !str(r.text, MAX_TEXT) || !str(r.author, MAX_NAME),
        ) ||
        typeof c.resolved !== "boolean"
      )
        fail();
    for (const v of review.versions)
      if (!str(v?.name, MAX_NAME) || !Array.isArray(v.runs)) fail();
    for (const item of [...review.comments, ...review.versions]) {
      if (
        !item ||
        !Number.isSafeInteger(item.id + 1) ||
        item.id < 1 ||
        ids.has(item.id)
      )
        fail();
      ids.add(item.id);
      nextId = Math.max(nextId, item.id + 1);
    }
    switch (event.type) {
      case "comment":
        if (
          review.comments.length >= 256 ||
          !str(event.quote, MAX_QUOTE) ||
          !str(event.text, MAX_TEXT) ||
          (event.author !== undefined && !str(event.author, MAX_NAME))
        )
          fail();
        review.comments.push({
          id: nextId,
          quote: event.quote,
          text: event.text,
          resolved: false,
          ...(event.author === undefined ? {} : { author: event.author }),
        });
        break;
      case "reply": {
        if (
          !Number.isSafeInteger(event.id) ||
          event.id < 1 ||
          !str(event.text, MAX_TEXT) ||
          !str(event.author, MAX_NAME)
        )
          fail();
        const comment = review.comments.find((x) => x.id === event.id);
        if (!comment || comment.resolved) fail();
        comment.replies ||= [];
        if (comment.replies.length >= MAX_REPLIES) fail();
        comment.replies.push({ text: event.text, author: event.author });
        break;
      }
      case "resolve": {
        if (!Number.isSafeInteger(event.id) || event.id < 1) fail();
        const comment = review.comments.find((x) => x.id === event.id);
        if (!comment) fail();
        comment.resolved = true;
        break;
      }
      case "checkpoint":
        if (
          !str(event.name, MAX_NAME) ||
          !Array.isArray(out.runs) ||
          review.versions.length >= MAX_VERSIONS
        )
          fail();
        review.versions.push({
          id: nextId,
          name: event.name,
          runs: copy(out.runs),
        });
        break;
      case "restore": {
        if (!Number.isSafeInteger(event.id) || event.id < 1) fail();
        const version = review.versions.find((x) => x.id === event.id);
        if (!version) fail();
        out.runs = copy(version.runs);
        break;
      }
      default:
        fail();
    }
    if (utf8Length(JSON.stringify(review)) > MAX_REVIEW_BYTES) fail();
    return out;
  };

  globalThis.ozmaCompare = (data, id) => {
    if (
      !data ||
      typeof data !== "object" ||
      !data.review ||
      !Array.isArray(data.review.versions) ||
      !Array.isArray(data.runs) ||
      !Number.isSafeInteger(id)
    )
      fail();
    const version = data.review.versions.find((v) => v && v.id === id);
    if (!version || !Array.isArray(version.runs)) fail();
    const text = (runs, depth = 0) => {
      if (depth > 64) fail();
      return runs
        .map((r) => {
          if (typeof r === "string") return r;
          if (typeof r?.text === "string") return r.text;
          if (typeof r?.value === "string") return r.value;
          if (r?.tag === "br") return "\n";
          if (!Array.isArray(r?.children)) return "";
          return (
            text(r.children, depth + 1) +
            (["p", "div", "li", "h1", "h2", "h3"].includes(r.tag) ? "\n" : "")
          );
        })
        .join("");
    };
    const before = Array.from(text(version.runs));
    const after = Array.from(text(data.runs));
    let start = 0;
    while (
      start < before.length &&
      start < after.length &&
      before[start] === after[start]
    )
      start++;
    let endBefore = before.length,
      endAfter = after.length;
    while (
      endBefore > start &&
      endAfter > start &&
      before[endBefore - 1] === after[endAfter - 1]
    ) {
      endBefore--;
      endAfter--;
    }
    return {
      before: before.slice(start, endBefore).join(""),
      after: after.slice(start, endAfter).join(""),
    };
  };
})();
