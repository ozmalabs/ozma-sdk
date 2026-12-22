(() => {
  "use strict";

  const MAX_REVIEW_BYTES = 256 * 1024;
  const MAX_QUOTE = 4096;
  const MAX_TEXT = 8192;
  const MAX_NAME = 128;
  const MAX_VERSIONS = 10;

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
          !str(event.text, MAX_TEXT)
        )
          fail();
        review.comments.push({
          id: nextId,
          quote: event.quote,
          text: event.text,
          resolved: false,
        });
        break;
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
    if (
      new TextEncoder().encode(JSON.stringify(review)).length > MAX_REVIEW_BYTES
    )
      fail();
    return out;
  };
})();
