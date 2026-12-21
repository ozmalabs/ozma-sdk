(function (root) {
  "use strict";
  const MAX = 500,
    SAFE = Number.MAX_SAFE_INTEGER;
  function fail(message) {
    throw new Error(message);
  }
  function clone(x) {
    return JSON.parse(JSON.stringify(x));
  }
  function num(x) {
    if (!Number.isSafeInteger(x) || x < 0) fail("unsafe native integer");
    return x;
  }
  function project(kind, value, revision) {
    if (kind !== "graph" && kind !== "seed") fail("kind must be graph or seed");
    if (!value || typeof value !== "object" || Array.isArray(value))
      fail("expected native object");
    const seed = kind === "seed",
      key = seed ? "local_id" : "id";
    const nodes = value.nodes || [],
      edges = value.edges || [];
    if (
      !Array.isArray(nodes) ||
      !Array.isArray(edges) ||
      nodes.length + edges.length > MAX
    )
      fail("unsupported resource size");
    const ids = new Set();
    const outNodes = nodes.map((n, i) => {
      if (!n || typeof n !== "object") fail("invalid node");
      const id = num(n[key]);
      if (ids.has(id)) fail("duplicate node id");
      ids.add(id);
      return {
        id: "n" + id,
        x: 30 + (i % 3) * 210,
        y: 40 + Math.floor(i / 3) * 135,
        w: 155,
        h: 80,
        type: "rect",
        label:
          typeof (n.attrs && n.attrs.name) === "string"
            ? n.attrs.name
            : typeof n.name === "string"
              ? n.name
              : n.type || "",
        fill: "#e0efff",
        semantic: {
          type: n.type,
          resource: "ocelot:" + kind + ":" + id,
          revision: revision,
          properties: clone(n.attrs || {}),
        },
      };
    });
    const outEdges = edges.map((e, i) => {
      function endpoint(v) {
        if (seed) {
          if (
            !v ||
            Object.keys(v).length !== 1 ||
            !Object.prototype.hasOwnProperty.call(v, "local")
          )
            fail("symbolic seed endpoint unsupported");
          v = v.local;
        }
        v = num(v);
        if (!ids.has(v)) fail("dangling endpoint");
        return "n" + v;
      }
      return {
        id: "e" + i,
        from: endpoint(e.src),
        to: endpoint(e.tgt),
        label: e.type || "",
        semantic: {
          type: e.type,
          resource: "ocelot:" + kind + ":" + (e.id === undefined ? i : e.id),
          revision: revision,
          properties: clone(e.attrs || {}),
        },
      };
    });
    return { profile: "ocelot", nodes: outNodes, edges: outEdges, ink: [] };
  }
  function materialize(kind, doc, original) {
    if (kind !== "graph" && kind !== "seed") fail("kind must be graph or seed");
    if (
      !doc ||
      doc.profile !== "ocelot" ||
      !Array.isArray(doc.nodes) ||
      !Array.isArray(doc.edges)
    )
      fail("invalid drawing document");
    if (doc.nodes.length + doc.edges.length > MAX)
      fail("unsupported resource size");
    const seed = kind === "seed",
      key = seed ? "local_id" : "id";
    let base =
      original == null
        ? seed
          ? {
              id: "new-seed",
              version: "1.0.0",
              depends_on: [],
              nodes: [],
              edges: [],
              productions: [],
              rules: [],
              reflexes: [],
            }
          : { next_id: 0, nodes: [], edges: [] }
        : clone(original);
    const oldNodes = new Map(
      (base.nodes || []).map((n) => ["n" + num(n[key]), n]),
    );
    const used = new Set(),
      nativeNodes = [],
      allocated = new Map();
    let next = seed ? 0 : num(base.next_id);
    for (const d of doc.nodes) {
      if (!d || typeof d.id !== "string") fail("invalid drawing node");
      let id;
      if (/^n(0|[1-9][0-9]*)$/.test(d.id)) id = num(Number(d.id.slice(1)));
      else {
        while (used.has(next) || oldNodes.has("n" + next)) next++;
        id = next++;
      }
      if (used.has(id)) fail("duplicate drawing id");
      used.add(id);
      allocated.set(d.id, id);
      const prior = oldNodes.get("n" + id),
        sem = d.semantic || {},
        row = prior ? clone(prior) : {};
      row[key] = id;
      row.type = sem.type || (prior && prior.type) || d.type || "node";
      const props = sem.properties || {};
      if (
        Object.keys(props).length ||
        (prior && Object.prototype.hasOwnProperty.call(prior, "attrs"))
      )
        row.attrs = clone(props);
      const oldLabel =
        prior && prior.attrs && typeof prior.attrs.name === "string"
          ? prior.attrs.name
          : (prior && prior.name) || (prior && prior.type) || "";
      if (d.label !== oldLabel) {
        if (
          prior &&
          prior.attrs &&
          Object.prototype.hasOwnProperty.call(prior.attrs, "name")
        )
          row.attrs.name = d.label;
        else row.name = d.label;
      }
      if (
        sem.properties &&
        Object.prototype.hasOwnProperty.call(sem.properties, "name") &&
        d.label === oldLabel &&
        prior &&
        prior.attrs &&
        Object.prototype.hasOwnProperty.call(prior.attrs, "name")
      )
        row.attrs.name = sem.properties.name;
      nativeNodes.push(row);
    }
    const nativeEdges = doc.edges.map((d, i) => {
      const sem = d.semantic || {},
        old = /^e(0|[1-9][0-9]*)$/.test(String(d.id))
          ? (base.edges || [])[Number(String(d.id).slice(1))]
          : null,
        row = old ? clone(old) : {};
      function ref(v) {
        if (typeof v !== "string" || !allocated.has(v))
          fail("invalid endpoint");
        const id = allocated.get(v);
        if (!used.has(id)) fail("dangling endpoint");
        return seed ? { local: id } : id;
      }
      row.src = ref(d.from);
      row.tgt = ref(d.to);
      row.type = sem.type || d.label || row.type || "edge";
      if (sem.properties && (Object.keys(sem.properties).length || row.attrs))
        row.attrs = clone(sem.properties);
      return row;
    });
    base.nodes = nativeNodes;
    base.edges = nativeEdges;
    if (!seed)
      base.next_id = Math.max(
        next,
        base.next_id || 0,
        ...Array.from(used, (x) => x + 1),
      );
    return base;
  }
  root.ozmaGraphIO = { project, materialize };
})(window);
