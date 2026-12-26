(function (root) {
  "use strict";

  // Allowlist mirrors office.js serialize/build.
  const allowedTags = new Set([
    "h1",
    "h2",
    "h3",
    "p",
    "div",
    "br",
    "b",
    "i",
    "strong",
    "em",
    "u",
    "s",
    "strike",
    "ul",
    "ol",
    "li",
    "span",
  ]);
  const alignments = new Set(["left", "center", "right"]);
  const fonts = new Set(["Arial", "Georgia", "monospace"]);
  const sizes = new Set(["12px", "16px", "24px", "32px"]);
  const fontTypes = new Set(["font-family", "font-size"]);
  const alignTypes = {
    "align-left": "left",
    "align-center": "center",
    "align-right": "right",
  };
  const maxDepth = 64;

  function isObject(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value);
  }

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function invalid(message) {
    throw new TypeError(message);
  }

  // Validate a node recursively and return its UTF-16 text length.
  function nodeLength(node, depth) {
    if (depth > maxDepth) invalid("writer node nesting too deep");
    if (!isObject(node)) invalid("invalid writer node");
    if (typeof node.text === "string") return node.text.length;
    if (typeof node.tag !== "string" || !allowedTags.has(node.tag)) {
      invalid("invalid writer tag");
    }
    if (node.align !== undefined && !alignments.has(node.align)) {
      invalid("invalid writer align");
    }
    if (node.font !== undefined && !fonts.has(node.font)) {
      invalid("invalid writer font");
    }
    if (node.size !== undefined && !sizes.has(node.size)) {
      invalid("invalid writer size");
    }
    if (node.indent !== undefined) {
      if (
        (typeof node.indent !== "string" && typeof node.indent !== "number") ||
        !/^[1-8]$/.test(String(node.indent))
      ) {
        invalid("invalid writer indent");
      }
    }
    if (node.children === undefined) return 0;
    if (!Array.isArray(node.children)) invalid("invalid writer children");
    let total = 0;
    for (let i = 0; i < node.children.length; i++) {
      total += nodeLength(node.children[i], depth + 1);
    }
    return total;
  }

  function totalLength(data) {
    if (!isObject(data)) invalid("invalid writer data");
    if (Array.isArray(data.runs)) {
      let total = 0;
      for (let i = 0; i < data.runs.length; i++) {
        total += nodeLength(data.runs[i], 0);
      }
      return total;
    }
    if (typeof data.text === "string") return data.text.length;
    invalid("invalid writer data");
  }

  function textLength(node) {
    if (typeof node.text === "string") return node.text.length;
    if (!Array.isArray(node.children)) return 0;
    let total = 0;
    for (let i = 0; i < node.children.length; i++) {
      total += textLength(node.children[i]);
    }
    return total;
  }

  // Rebuild children, wrapping only the selected slice of each text leaf
  // in a span. Partial leaves are split; unselected pieces stay plain text.
  function wrapChildren(children, state) {
    const out = [];
    for (let i = 0; i < children.length; i++) {
      const child = children[i];
      if (typeof child.text === "string") {
        const leafStart = state.pos;
        const leafEnd = leafStart + child.text.length;
        state.pos = leafEnd;
        const from = Math.max(leafStart, state.start);
        const to = Math.min(leafEnd, state.end);
        if (to <= from) {
          out.push(child);
          continue;
        }
        if (from > leafStart)
          out.push({ text: child.text.slice(0, from - leafStart) });
        const span = { tag: "span" };
        if (state.key === "font") span.font = state.value;
        else span.size = state.value;
        span.children = [
          { text: child.text.slice(from - leafStart, to - leafStart) },
        ];
        out.push(span);
        if (to < leafEnd) out.push({ text: child.text.slice(to - leafStart) });
      } else if (Array.isArray(child.children)) {
        out.push(
          Object.assign({}, child, {
            children: wrapChildren(child.children, state),
          }),
        );
      } else {
        out.push(child);
      }
    }
    return out;
  }

  function ozmaWriterEdit(data, event) {
    if (!isObject(data) || !isObject(event)) invalid("invalid writer edit");
    const length = totalLength(data);

    const type = event.type;
    if (
      !fontTypes.has(type) &&
      !Object.prototype.hasOwnProperty.call(alignTypes, type) &&
      type !== "indent-paragraph" &&
      type !== "outdent-paragraph"
    ) {
      invalid("invalid writer operation");
    }

    const start = event.start;
    const end = event.end;
    if (
      !Number.isInteger(start) ||
      !Number.isInteger(end) ||
      start < 0 ||
      start > end ||
      (start === end && fontTypes.has(type)) ||
      end > length
    ) {
      throw new RangeError("selection out of bounds");
    }

    let fontKey = null;
    if (type === "font-family") {
      if (!fonts.has(event.value)) invalid("invalid font family");
      fontKey = "font";
    } else if (type === "font-size") {
      if (!sizes.has(event.value)) invalid("invalid font size");
      fontKey = "size";
    }

    const useRuns = Array.isArray(data.runs);
    const out = clone(data);
    delete out.text;
    let runs;
    if (useRuns) {
      runs = out.runs;
    } else {
      // Root plain text becomes a single paragraph.
      runs = [{ tag: "p", children: [{ text: data.text }] }];
    }

    if (fontKey) {
      const state = {
        pos: 0,
        start: start,
        end: end,
        key: fontKey,
        value: event.value,
      };
      out.runs = wrapChildren(runs, state);
      totalLength(out);
      return out;
    }

    const blocks = new Set(["p", "div", "h1", "h2", "h3", "ul", "ol", "li"]);
    const normalized = [];
    let paragraph = null;
    for (const run of runs) {
      if (blocks.has(run.tag)) {
        normalized.push(run);
        paragraph = null;
        continue;
      }
      if (!paragraph) {
        paragraph = { tag: "p", children: [] };
        normalized.push(paragraph);
      }
      paragraph.children.push(run);
    }
    runs = normalized;
    let pos = 0;
    for (let i = 0; i < runs.length; i++) {
      const run = runs[i];
      const paraStart = pos;
      const paraEnd = pos + textLength(run);
      pos = paraEnd;
      if (start === end) {
        if (start < paraStart || (start >= paraEnd && i < runs.length - 1))
          continue;
      } else if (paraStart === paraEnd || paraStart >= end || start >= paraEnd)
        continue;
      if (!isObject(run) || typeof run.tag !== "string") continue;
      if (Object.prototype.hasOwnProperty.call(alignTypes, type)) {
        run.align = alignTypes[type];
      } else {
        const current =
          typeof run.indent === "string" || typeof run.indent === "number"
            ? /^[1-8]$/.test(String(run.indent))
              ? Number(run.indent)
              : 0
            : 0;
        if (type === "indent-paragraph") {
          run.indent = String(Math.min(8, current + 1));
        } else if (current > 1) {
          run.indent = String(current - 1);
        } else {
          delete run.indent;
        }
      }
    }
    out.runs = runs;
    return out;
  }

  root.ozmaWriterEdit = ozmaWriterEdit;
  root.ozmaValidateWriter = totalLength;
})(globalThis);
