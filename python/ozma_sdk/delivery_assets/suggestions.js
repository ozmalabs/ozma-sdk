(() => {
  "use strict";

  const MAX_TEXT = 1048576;
  const MAX_REPLACEMENT = 4096;
  const MAX_AUTHOR = 128;
  const MAX_SUGGESTIONS = 256;
  const MAX_DEPTH = 64;
  const STATUSES = {
    pending: true,
    accepted: true,
    rejected: true,
    stale: true,
  };

  function fail(message) {
    throw new TypeError(message || "Invalid suggestion event");
  }
  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }
  function clone(value, seen) {
    if (value === null || typeof value !== "object") return value;
    if (seen.has(value)) fail("Invalid suggestion data: circular reference");
    seen.add(value);
    const out = Array.isArray(value) ? [] : {};
    const keys = Object.keys(value);
    for (let i = 0; i < keys.length; i++)
      out[keys[i]] = clone(value[keys[i]], seen);
    seen.delete(value);
    return out;
  }
  function validReplacement(value) {
    return (
      typeof value === "string" &&
      value.length <= MAX_REPLACEMENT &&
      value.indexOf("\n") === -1 &&
      value.indexOf("\r") === -1
    );
  }
  function validAuthor(value) {
    return (
      typeof value === "string" &&
      value.length >= 1 &&
      value.length <= MAX_AUTHOR &&
      value.trim().length > 0
    );
  }
  function validateRuns(node, depth) {
    if (depth > MAX_DEPTH || !isObject(node))
      fail("Invalid suggestion data: malformed runs");
    if (Object.prototype.hasOwnProperty.call(node, "text")) {
      if (typeof node.text !== "string")
        fail("Invalid suggestion data: malformed text node");
      return;
    }
    if (typeof node.tag !== "string" || node.tag.length === 0)
      fail("Invalid suggestion data: malformed element node");
    if (node.children !== undefined) {
      if (!Array.isArray(node.children))
        fail("Invalid suggestion data: malformed element children");
      for (let i = 0; i < node.children.length; i++)
        validateRuns(node.children[i], depth + 1);
    }
  }
  function collect(node, depth, segments, state) {
    if (Object.prototype.hasOwnProperty.call(node, "text")) {
      segments.push({
        node,
        start: state.at,
        end: state.at + node.text.length,
      });
      state.at += node.text.length;
      state.text += node.text;
      return;
    }
    if (Array.isArray(node.children)) {
      for (let i = 0; i < node.children.length; i++)
        collect(node.children[i], depth + 1, segments, state);
    }
  }
  function validateSuggestion(item) {
    if (
      !isObject(item) ||
      !Number.isSafeInteger(item.id) ||
      item.id < 1 ||
      !Number.isSafeInteger(item.start) ||
      !Number.isSafeInteger(item.end) ||
      item.start < 0 ||
      item.end < item.start ||
      typeof item.quote !== "string" ||
      !validReplacement(item.replacement) ||
      !validAuthor(item.author) ||
      !STATUSES[item.status]
    )
      fail("Invalid suggestion data: malformed suggestion");
  }
  function applyReplacement(runs, start, end, replacement) {
    const segments = [];
    const state = { at: 0, text: "" };
    for (const node of runs) collect(node, 0, segments, state);
    let inserted = false;
    for (const segment of segments) {
      const localStart =
        Math.min(Math.max(start, segment.start), segment.end) - segment.start;
      const localEnd =
        Math.min(Math.max(end, segment.start), segment.end) - segment.start;
      if (localStart < localEnd) {
        segment.node.text =
          segment.node.text.slice(0, localStart) +
          (inserted ? "" : replacement) +
          segment.node.text.slice(localEnd);
        inserted = true;
      } else if (
        start === end &&
        !inserted &&
        segment.start <= start &&
        start <= segment.end
      ) {
        segment.node.text =
          segment.node.text.slice(0, localStart) +
          replacement +
          segment.node.text.slice(localStart);
        inserted = true;
      }
    }
    if (start === end && !inserted) runs.push({ text: replacement });
  }

  globalThis.ozmaSuggest = (data, event) => {
    if (!isObject(data) || !isObject(event)) fail();
    const out = clone(data, new Set());
    if (!Array.isArray(out.runs)) {
      if (typeof out.text === "string") {
        out.runs = [{ text: out.text }];
        delete out.text;
      } else {
        fail("Invalid suggestion data: missing runs");
      }
    }
    for (const node of out.runs) validateRuns(node, 0);
    if (out.suggestions === undefined) out.suggestions = [];
    if (
      !Array.isArray(out.suggestions) ||
      out.suggestions.length > MAX_SUGGESTIONS
    )
      fail();
    const ids = new Set();
    let nextId = 1;
    for (const item of out.suggestions) {
      validateSuggestion(item);
      if (ids.has(item.id))
        fail("Invalid suggestion data: duplicate suggestion id");
      ids.add(item.id);
      nextId = Math.max(nextId, item.id + 1);
      if (!Number.isSafeInteger(nextId)) fail();
    }
    const segments = [];
    const state = { at: 0, text: "" };
    for (const node of out.runs) collect(node, 0, segments, state);
    if (state.text.length > MAX_TEXT)
      fail("Invalid suggestion data: text too large");
    const flat = state.text;

    switch (event.type) {
      case "suggest": {
        if (
          !Number.isSafeInteger(event.start) ||
          !Number.isSafeInteger(event.end) ||
          event.start < 0 ||
          event.end < event.start ||
          event.end > flat.length ||
          event.end - event.start > 4096 ||
          !validReplacement(event.replacement) ||
          !validAuthor(event.author) ||
          out.suggestions.length >= MAX_SUGGESTIONS
        )
          fail();
        out.suggestions.push({
          id: nextId,
          start: event.start,
          end: event.end,
          quote: flat.slice(event.start, event.end),
          replacement: event.replacement,
          author: event.author,
          status: "pending",
        });
        break;
      }
      case "accept": {
        if (!Number.isSafeInteger(event.id) || event.id < 1) fail();
        const target = out.suggestions.find((item) => item.id === event.id);
        if (!target || target.status !== "pending")
          fail("Invalid suggestion event: suggestion is not pending");
        if (
          target.start < 0 ||
          target.end < target.start ||
          target.end > flat.length
        )
          fail("Invalid suggestion event: stale suggestion quote");
        if (flat.slice(target.start, target.end) !== target.quote)
          fail("Invalid suggestion event: stale suggestion quote");
        const delta = target.replacement.length - (target.end - target.start);
        if (flat.length + delta > MAX_TEXT) fail();
        const left = target.start;
        const right = target.end;
        applyReplacement(out.runs, left, right, target.replacement);
        target.status = "accepted";
        for (const item of out.suggestions) {
          if (item === target || item.status !== "pending") continue;
          if (item.end <= left) continue;
          if (item.start >= right) {
            item.start += delta;
            item.end += delta;
          } else {
            item.status = "stale";
          }
        }
        break;
      }
      case "reject": {
        if (!Number.isSafeInteger(event.id) || event.id < 1) fail();
        const target = out.suggestions.find((item) => item.id === event.id);
        if (!target || target.status !== "pending")
          fail("Invalid suggestion event: suggestion is not pending");
        target.status = "rejected";
        break;
      }
      default:
        fail();
    }
    if (JSON.stringify(out.suggestions).length > 131072)
      fail("Suggestion storage full");
    return out;
  };
})();
