(() => {
  "use strict";
  const fail = (message) => {
    throw new Error("OzmaDraw draw.io: " + message);
  };
  const safeId = (v) => typeof v === "string" && /^[\w-]{1,80}$/.test(v);
  const esc = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&apos;",
        })[c],
    );
  const validate = (doc) => {
    if (
      !doc ||
      !Array.isArray(doc.nodes) ||
      !Array.isArray(doc.edges) ||
      !Array.isArray(doc.ink ?? [])
    )
      fail("expected nodes, edges, and ink arrays");
    if (doc.nodes.length > 500 || doc.edges.length > 500)
      fail("too many shapes or edges (limit 500)");
    const ids = new Set();
    for (const n of doc.nodes) {
      if (!n || !safeId(n.id) || n.id === "0" || n.id === "1" || ids.has(n.id))
        fail("invalid or duplicate node ID");
      ids.add(n.id);
      if (!["rect", "ellipse", "diamond", "sticky", "text"].includes(n.type))
        fail("unsupported node type");
      if (![n.x, n.y, n.w, n.h].every(Number.isFinite) || n.w <= 0 || n.h <= 0)
        fail("invalid node geometry");
      if (n.label != null && typeof n.label !== "string") fail("invalid label");
      if (n.fill != null && !/^#[0-9a-fA-F]{6}$/.test(n.fill))
        fail("invalid fill color");
    }
    const edgeIds = new Set();
    for (const e of doc.edges) {
      if (!e || !safeId(e.id) || ids.has(e.id) || edgeIds.has(e.id))
        fail("invalid or duplicate edge ID");
      edgeIds.add(e.id);
      if (!ids.has(e.from) || !ids.has(e.to)) fail("dangling edge endpoint");
      if (e.label != null && typeof e.label !== "string")
        fail("invalid edge label");
    }
  };
  const encode = (doc) => {
    validate(doc);
    let cells = '<mxCell id="0"/><mxCell id="1" parent="0"/>';
    for (const n of doc.nodes) {
      const shape =
        n.type === "sticky"
          ? "shape=note;whiteSpace=wrap;"
          : n.type === "text"
            ? "text;html=0;"
            : `shape=${n.type === "rect" ? "rectangle" : n.type === "diamond" ? "rhombus" : n.type};`;
      cells += `<mxCell id="${esc(n.id)}" value="${esc(n.label)}" style="${shape}html=0;fontFamily=Inter;fontSize=14;fillColor=${esc(n.fill || "#ffffff")};" vertex="1" parent="1"><mxGeometry x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" as="geometry"/></mxCell>`;
    }
    for (const e of doc.edges)
      cells += `<mxCell id="${esc(e.id)}" value="${esc(e.label)}" style="endArrow=block;html=0;fontFamily=Inter;fontSize=14;" edge="1" parent="1" source="${esc(e.from)}" target="${esc(e.to)}"><mxGeometry relative="1" as="geometry"/></mxCell>`;
    return `<mxfile><diagram name="Page-1"><mxGraphModel page="0"><root>${cells}</root></mxGraphModel></diagram></mxfile>`;
  };
  const decode = (xml) => {
    if (typeof xml !== "string" || /<!DOCTYPE/i.test(xml))
      fail("DOCTYPE is forbidden");
    const d = new DOMParser().parseFromString(xml, "application/xml");
    if (d.querySelector("parsererror")) fail("malformed XML");
    const root = d.documentElement;
    if (
      root?.tagName !== "mxfile" ||
      root.children.length !== 1 ||
      root.children[0].tagName !== "diagram"
    )
      fail("compressed or multiple-page data is unsupported");
    const diagram = root.children[0];
    if (
      diagram.children.length !== 1 ||
      diagram.firstElementChild.tagName !== "mxGraphModel"
    )
      fail("compressed diagram data is unsupported");
    const model = diagram.firstElementChild;

    const cells = Array.from(model.querySelectorAll("root > mxCell"));
    if (
      cells.some(
        (c) =>
          c.getAttribute("style")?.includes("html=1") ||
          /(?:https?:|file:|data:|javascript:)/i.test(
            c.getAttribute("style") || "",
          ),
      )
    )
      fail("unsafe styles or URLs are unsupported");
    const nodes = [],
      edges = [];
    for (const c of cells) {
      const id = c.getAttribute("id");
      if (id === "0" || id === "1") continue;
      if (c.getAttribute("vertex") === "1") {
        const g = c.querySelector(":scope > mxGeometry"),
          style = c.getAttribute("style") || "";
        if (!g) fail("missing node geometry");
        const type = /shape=ellipse(?:;|$)/.test(style)
          ? "ellipse"
          : /shape=(?:rhombus|diamond)(?:;|$)/.test(style)
            ? "diamond"
            : /text;/.test(style)
              ? "text"
              : /shape=note(?:;|$)/.test(style)
                ? "sticky"
                : "rect";
        nodes.push({
          id,
          type,
          x: Number(g.getAttribute("x")),
          y: Number(g.getAttribute("y")),
          w: Number(g.getAttribute("width")),
          h: Number(g.getAttribute("height")),
          label: c.getAttribute("value") || "",
          fill:
            (style.match(/fillColor=(#[0-9a-fA-F]{6})/) || [])[1] || "#ffffff",
        });
      } else if (c.getAttribute("edge") === "1")
        edges.push({
          id,
          from: c.getAttribute("source"),
          to: c.getAttribute("target"),
          label: c.getAttribute("value") || "",
        });
      else fail("unsupported graph cell");
    }
    const result = { nodes, edges, ink: [] };
    validate(result);
    return result;
  };
  window.ozmaDrawIO = { encode, decode };
})();
