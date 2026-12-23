// A bounded, stored ZIP containing only generated package parts and literal text.
(() => {
  const bytes = new TextEncoder();
  function pack(parts, body) {
    const data = [],
      index = [];
    let at = 0,
      size = 0;
    const le = (...fields) =>
      Uint8Array.from(
        fields.flatMap(([n, count]) =>
          Array.from({ length: count }, (_, i) => (n >>> (8 * i)) & 255),
        ),
      );
    for (const [name, template] of Object.entries(parts)) {
      const key = bytes.encode(name),
        value = bytes.encode(
          Array.isArray(template) ? template.join(body) : template,
        );
      if (value.length > 1048576) throw Error("Document too large");
      let crc = -1;
      for (const b of value) {
        crc ^= b;
        for (let i = 0; i < 8; i++)
          crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
      }
      const fields = le(
        [20, 2],
        [0, 2],
        [0, 2],
        [0, 2],
        [33, 2],
        [~crc, 4],
        [value.length, 4],
        [value.length, 4],
        [key.length, 2],
        [0, 2],
      );
      data.push(le([0x04034b50, 4]), fields, key, value);
      index.push(
        le([0x02014b50, 4], [20, 2]),
        fields,
        le([0, 2], [0, 2], [0, 2], [0, 4], [at, 4]),
        key,
      );
      at += 30 + key.length + value.length;
      size += 46 + key.length;
    }
    const n = Object.keys(parts).length;
    return new Blob([
      ...data,
      ...index,
      le([0x06054b50, 4], [0, 4], [n, 2], [n, 2], [size, 4], [at, 4], [0, 2]),
    ]);
  }
  function literal(s, p) {
    if (
      typeof s !== "string" ||
      s.length > 4096 ||
      /[\x00-\x08\x0b-\x0d\x0e-\x1f\ufffe\uffff]/.test(s)
    )
      throw Error("Invalid literal");
    const value = s
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;");
    return (
      `<${p}:t xml:space="preserve"` + (value ? `>${value}</${p}:t>` : " />")
    );
  }
  function column(n) {
    return (
      (n >= 26 ? column(Math.floor(n / 26) - 1) : "") +
      String.fromCharCode(65 + (n % 26))
    );
  }
  globalThis.ozmaOfficeExport = (fmt, data) => {
    let body;
    if (fmt === "docx") {
      const paragraphs = [""];
      function walk(nodes, depth) {
        if (depth > 64 || !Array.isArray(nodes)) throw Error("Invalid runs");
        for (const node of nodes) {
          if (typeof node.text === "string")
            paragraphs[paragraphs.length - 1] += node.text;
          else if (node.tag === "br") paragraphs.push("");
          else {
            const block = ["p", "div", "h1", "h2", "h3", "li"].includes(
              node.tag,
            );
            if (block && paragraphs.at(-1)) paragraphs.push("");
            walk(node.children, depth + 1);
            if (block) paragraphs.push("");
          }
        }
      }
      walk(data.runs ?? [{ text: data.text ?? "" }], 0);
      if (paragraphs.length > 1 && !paragraphs.at(-1)) paragraphs.pop();
      body = paragraphs
        .map((s) => `<w:p><w:r>${literal(s, "w")}</w:r></w:p>`)
        .join("");
    } else if (fmt === "xlsx") {
      if (
        !Array.isArray(data.cells) ||
        data.cells.length !== data.rows ||
        data.rows < 1 ||
        data.rows > 500 ||
        data.cols < 1 ||
        data.cols > 100
      )
        throw Error("Invalid grid");
      body = [
        Array.from({ length: data.cols }, (_, i) => column(i)),
        ...data.cells,
      ]
        .map((row, r) => {
          if (row.length !== data.cols) throw Error("Invalid row");
          return (
            `<s:row r="${r + 1}">` +
            row
              .map(
                (v, c) =>
                  `<s:c r="${column(c)}${r + 1}" t="inlineStr"><s:is>${literal(v, "s")}</s:is></s:c>`,
              )
              .join("") +
            "</s:row>"
          );
        })
        .join("");
    } else throw Error("Unknown format");
    return pack(ozmaOfficeParts[fmt], body);
  };
})();
