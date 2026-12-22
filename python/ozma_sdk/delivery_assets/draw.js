(() => {
  "use strict";
  const LIMIT = 500,
    semanticDefault = (edge, profile) => ({
      type: ({
        flowchart: ["Process", "Flow"],
        architecture: ["Client", "Service"],
        network: ["Device", "Router"],
        database: ["Table", "Relation"],
        uml: ["Class", "Association"],
        mindmap: ["Topic", "Branch"],
        workflow: ["Load", "Transform"],
        ocelot: ["Evidence", "supports/informs"],
        ozagia: ["Goal", "Plan"],
        queue: ["Producer", "Queue"],
        studio: ["Shot", "Clip"],
      }[profile] || ["Note", "Link"])[edge ? 1 : 0],
      resource: "",
      revision: "",
      properties: {},
    }),
    clamp = (n, a, b) => Math.max(a, Math.min(b, Number(n) || 0));
  function cleanSemantic(s) {
    if (!s || typeof s !== "object" || Array.isArray(s)) return undefined;
    let properties = {};
    try {
      const p = s.properties;
      if (p && typeof p === "object" && !Array.isArray(p))
        properties = JSON.parse(JSON.stringify(p));
    } catch {}
    return {
      type: typeof s.type === "string" ? s.type.slice(0, 200) : "",
      resource: typeof s.resource === "string" ? s.resource.slice(0, 2000) : "",
      revision: typeof s.revision === "string" ? s.revision.slice(0, 200) : "",
      properties,
    };
  }
  function ozmaDraw(container, data, change) {
    if (!container || typeof change !== "function")
      throw new TypeError("container and change callback required");
    const uid = () => crypto.randomUUID();
    const doc = {
        nodes: [],
        edges: [],
        ink: [],
        profile: data?.profile || "whiteboard",
      },
      validText = (v) => (typeof v === "string" ? v.slice(0, 500) : "");
    if (data && typeof data === "object") {
      for (const n of Array.isArray(data.nodes)
        ? data.nodes.slice(0, LIMIT)
        : [])
        if (n && /^[\w-]{1,80}$/.test(String(n.id || "")))
          doc.nodes.push({
            id: String(n.id),
            type: ["rect", "ellipse", "diamond", "sticky", "text"].includes(
              n.type,
            )
              ? n.type
              : "rect",
            x: clamp(n.x, -1e5, 1e5),
            y: clamp(n.y, -1e5, 1e5),
            w: clamp(n.w, 30, 1000) || 140,
            h: clamp(n.h, 25, 1000) || 90,
            label: validText(n.label),
            semantic:
              cleanSemantic(n.semantic) || semanticDefault(false, doc.profile),
            fill: /^#[\da-f]{6}$/i.test(n.fill || "") ? n.fill : "#ffffff",
          });
      const ids = new Set(doc.nodes.map((n) => n.id));
      doc.edges = (Array.isArray(data.edges) ? data.edges.slice(0, LIMIT) : [])
        .filter((e) => e && ids.has(e.from) && ids.has(e.to))
        .map((e) => ({
          id: /^[\w-]{1,80}$/.test(String(e.id || "")) ? String(e.id) : uid(),
          from: e.from,
          to: e.to,
          label: validText(e.label),
          semantic: cleanSemantic(e.semantic),
        }));
      doc.ink = (Array.isArray(data.ink) ? data.ink.slice(0, 200) : [])
        .filter((p) => Array.isArray(p.points))
        .map((p) => ({
          id: /^[\w-]{1,80}$/.test(String(p.id || "")) ? String(p.id) : uid(),
          points: p.points
            .slice(0, 2000)
            .map((q) => [clamp(q[0], -1e5, 1e5), clamp(q[1], -1e5, 1e5)]),
        }));
    }
    let tool = "select",
      scale = 1,
      pan = { x: 0, y: 0 },
      selected = null,
      connect = null,
      draft = null,
      moved = false;
    const root = document.createElement("section");
    root.className = "ozdraw";
    const toolbar = document.createElement("div");
    toolbar.className = "ozdraw-tools";
    const tools = [
        "Select",
        "Rectangle",
        "Ellipse",
        "Diamond",
        "Sticky note",
        "Text",
        "Connect",
        "Pen",
        "Pan",
      ],
      buttons = {};
    for (const name of tools) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = name;
      b.setAttribute("aria-label", name);
      b.onclick = () => {
        tool = name.toLowerCase();
        if (tool === "sticky note") tool = "sticky";
        if (tool === "rectangle") tool = "rect";
        updateTools();
        if (["rect", "ellipse", "diamond", "sticky", "text"].includes(tool)) {
          const n = {
            id: uid(),
            type: tool,
            x: 35 + (doc.nodes.length % 4) * 205,
            y: 80 + Math.floor(doc.nodes.length / 4) * 145,
            w: 140,
            h: 90,
            label: tool === "sticky" ? "Note" : "",
            semantic: semanticDefault(false, doc.profile),
            fill: tool === "sticky" ? "#fff1a8" : "#ffffff",
          };
          if (doc.nodes.length >= LIMIT) {
            err.textContent = "Node limit reached";
            return;
          }
          doc.nodes.push(n);
          selected = n.id;
          tool = "select";
          updateTools();
          emit();
          render();
          renderInspector();
        }
      };
      toolbar.append(b);
      buttons[name] = b;
    }
    const lens =
      typeof window.ozmaLenses === "function"
        ? window.ozmaLenses(toolbar, doc, emit, render, fit)
        : null;
    const body = document.createElement("div");
    body.className = "ozdraw-body";
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("role", "application");
    svg.setAttribute("aria-label", "Diagram canvas");
    svg.classList.add("ozdraw-canvas");
    const defs = document.createElementNS(svg.namespaceURI, "defs"),
      marker = document.createElementNS(svg.namespaceURI, "marker");
    marker.id = "ozdraw-arrow";
    marker.setAttribute("viewBox", "0 0 10 10");
    marker.setAttribute("refX", "9");
    marker.setAttribute("refY", "5");
    marker.setAttribute("markerWidth", "7");
    marker.setAttribute("markerHeight", "7");
    marker.setAttribute("orient", "auto-start-reverse");
    const arrow = document.createElementNS(svg.namespaceURI, "path");
    arrow.setAttribute("d", "M 0 0 L 10 5 L 0 10 z");
    arrow.setAttribute("fill", "#53677f");
    marker.append(arrow);
    const pattern = document.createElementNS(svg.namespaceURI, "pattern");
    pattern.id = "ozdraw-grid";
    pattern.setAttribute("width", "20");
    pattern.setAttribute("height", "20");
    pattern.setAttribute("patternUnits", "userSpaceOnUse");
    const dot = document.createElementNS(svg.namespaceURI, "circle");
    dot.setAttribute("cx", "1");
    dot.setAttribute("cy", "1");
    dot.setAttribute("r", "1");
    dot.setAttribute("fill", "#aeb9c9");
    pattern.append(dot);
    defs.append(marker, pattern);
    svg.append(defs);
    const bg = document.createElementNS(svg.namespaceURI, "rect");
    bg.setAttribute("width", "100%");
    bg.setAttribute("height", "100%");
    bg.setAttribute("fill", "url(#ozdraw-grid)");
    svg.append(bg);
    const stage = document.createElementNS(svg.namespaceURI, "g");
    svg.append(stage);
    body.append(svg);
    const inspector = document.createElement("aside");
    inspector.className = "ozdraw-inspector";
    inspector.setAttribute("aria-label", "Inspector");
    root.append(toolbar, body, inspector);
    container.append(root);
    for (const [label, fn] of [
      ["−", () => zoom(0.8)],
      ["+", () => zoom(1.25)],
      ["Fit", fit],
    ]) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = label;
      b.setAttribute(
        "aria-label",
        label === "Fit" ? "Fit drawing" : "Zoom " + label,
      );
      b.onclick = fn;
      toolbar.append(b);
    }
    const ex = document.createElement("button");
    ex.type = "button";
    ex.textContent = "Export SVG";
    ex.onclick = () => {
      const s = exportSVG();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([s], { type: "image/svg+xml" }));
      a.download = "drawing.svg";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    };
    toolbar.append(ex);
    function emit() {
      change(structuredClone(doc));
    }
    function updateTools() {
      Object.entries(buttons).forEach(([n, b]) =>
        b.setAttribute(
          "aria-pressed",
          String(
            ({ Rectangle: "rect", "Sticky note": "sticky" }[n] ||
              n.toLowerCase()) === tool,
          ),
        ),
      );
    }
    function xy(e) {
      const r = svg.getBoundingClientRect();
      return [
        (e.clientX - r.left - pan.x) / scale,
        (e.clientY - r.top - pan.y) / scale,
      ];
    }
    function zoom(f) {
      scale = clamp(scale * f, 0.2, 4);
      render();
    }
    function fit() {
      const b = stage.getBBox();
      if (!b.width && !b.height) {
        scale = 1;
        pan = { x: 0, y: 0 };
      } else {
        const r = svg.getBoundingClientRect(),
          pad = 30;
        scale = clamp(
          Math.min(
            (r.width - 2 * pad) / Math.max(1, b.width),
            (r.height - 2 * pad) / Math.max(1, b.height),
          ),
          0.2,
          4,
        );
        pan = { x: pad - b.x * scale, y: pad - b.y * scale };
      }
      render();
    }
    function shapePath(n) {
      if (n.type === "diamond")
        return `M ${n.w / 2} 0 L ${n.w} ${n.h / 2} L ${n.w / 2} ${n.h} L 0 ${n.h / 2} Z`;
      return null;
    }
    function render() {
      stage.replaceChildren();
      stage.setAttribute(
        "transform",
        `translate(${pan.x} ${pan.y}) scale(${scale})`,
      );
      doc.edges.forEach((e) => {
        const a = doc.nodes.find((n) => n.id === e.from),
          b = doc.nodes.find((n) => n.id === e.to);
        if (!a || !b) return;
        const x1 = a.x + a.w / 2,
          y1 = a.y + a.h / 2,
          dx = b.x + b.w / 2 - x1,
          dy = b.y + b.h / 2 - y1,
          len = Math.hypot(dx, dy) || 1,
          ra =
            1 /
            Math.max(
              Math.abs(dx) / (a.w / 2) || 0,
              Math.abs(dy) / (a.h / 2) || 0,
            ),
          rb =
            1 /
            Math.max(
              Math.abs(dx) / (b.w / 2) || 0,
              Math.abs(dy) / (b.h / 2) || 0,
            ),
          x2 = b.x + b.w / 2 - dx * rb,
          y2 = b.y + b.h / 2 - dy * rb;
        const g = document.createElementNS(svg.namespaceURI, "g"),
          p = document.createElementNS(svg.namespaceURI, "path");
        g.dataset.edge = e.id;
        p.setAttribute("d", `M${x1 + dx * ra} ${y1 + dy * ra} L${x2} ${y2}`);
        p.setAttribute("marker-end", "url(#ozdraw-arrow)");
        p.setAttribute("fill", "none");
        p.setAttribute("stroke", "#53677f");
        p.setAttribute("stroke-width", "2");
        g.append(p);
        if (lens) lens.decorate(g, e, true);
        if (e.label) {
          const t = document.createElementNS(svg.namespaceURI, "text");
          t.setAttribute("x", (x1 + dx * ra + x2) / 2);
          t.setAttribute("y", (y1 + dy * ra + y2) / 2 - 8);
          t.setAttribute("text-anchor", "middle");
          t.textContent = e.label;
          g.append(t);
        }
        g.addEventListener("click", (event) => {
          event.stopPropagation();
          selected = e.id;
          renderInspector();
          render();
        });
        stage.append(g);
      });
      doc.nodes.forEach((n) => {
        const g = document.createElementNS(svg.namespaceURI, "g");
        g.dataset.node = n.id;
        g.setAttribute("transform", `translate(${n.x} ${n.y})`);
        let sh;
        if (n.type === "diamond") {
          sh = document.createElementNS(svg.namespaceURI, "polygon");
          sh.setAttribute(
            "points",
            `${n.w / 2},0 ${n.w},${n.h / 2} ${n.w / 2},${n.h} 0,${n.h / 2}`,
          );
        } else if (n.type === "ellipse") {
          sh = document.createElementNS(svg.namespaceURI, "ellipse");
          sh.setAttribute("cx", n.w / 2);
          sh.setAttribute("cy", n.h / 2);
          sh.setAttribute("rx", n.w / 2);
          sh.setAttribute("ry", n.h / 2);
        } else {
          sh = document.createElementNS(svg.namespaceURI, "rect");
          sh.setAttribute("width", n.w);
          sh.setAttribute("height", n.h);
          if (n.type === "sticky") sh.setAttribute("rx", "5");
        }
        sh.setAttribute("fill", n.fill);
        sh.setAttribute("stroke", selected === n.id ? "#4361ee" : "#74849a");
        sh.setAttribute("stroke-width", "2");
        g.append(sh);
        const t = document.createElementNS(svg.namespaceURI, "text");
        t.setAttribute("x", n.w / 2);
        t.setAttribute("y", n.h / 2);
        t.setAttribute("text-anchor", "middle");
        t.setAttribute("dominant-baseline", "middle");
        t.textContent = n.label;
        g.append(t);
        if (lens) lens.decorate(g, n, false);
        g.addEventListener("pointerdown", (e) => {
          e.stopPropagation();
          if (tool === "connect") {
            if (connect && connect !== n.id) {
              if (doc.edges.length >= LIMIT) {
                err.textContent = "Connector limit reached";
                return;
              }
              doc.edges.push({
                id: uid(),
                from: connect,
                to: n.id,
                label: "",
                semantic: semanticDefault(true, doc.profile),
              });
              connect = null;
              tool = "select";
              updateTools();
              emit();
              render();
            } else connect = n.id;
            return;
          }
          if (tool !== "select") return;
          selected = n.id;
          draft = { n, at: xy(e), x: n.x, y: n.y };
          svg.setPointerCapture(e.pointerId);
          renderInspector();
        });
        stage.append(g);
      });
      for (const p of doc.ink) {
        const path = document.createElementNS(svg.namespaceURI, "path");
        path.setAttribute(
          "d",
          p.points.map((q, i) => (i ? "L" : "M") + q[0] + " " + q[1]).join(" "),
        );
        path.setAttribute("fill", "none");
        path.setAttribute("stroke", "#253650");
        path.setAttribute("stroke-width", "3");
        path.setAttribute("stroke-linecap", "round");
        stage.append(path);
      }
      if (draft?.points) {
        const path = document.createElementNS(svg.namespaceURI, "path");
        path.dataset.preview = "";
        path.setAttribute(
          "d",
          draft.points
            .map((q, i) => (i ? "L" : "M") + q[0] + " " + q[1])
            .join(" "),
        );
        path.setAttribute("fill", "none");
        path.setAttribute("stroke", "#253650");
        path.setAttribute("stroke-width", "3");
        stage.append(path);
      }
    }
    const err = document.createElement("span");
    err.setAttribute("role", "alert");
    toolbar.append(err);
    const dx = document.createElement("button");
    dx.type = "button";
    dx.textContent = "Export .drawio";
    dx.onclick = () => {
      err.textContent = doc.ink.length
        ? "Warning: ink strokes are omitted from draw.io export."
        : "";
      try {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(
          new Blob([window.ozmaDrawIO.encode(doc)], {
            type: "application/xml",
          }),
        );
        a.download = "drawing.drawio";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      } catch (e) {
        err.textContent = e.message;
      }
    };
    toolbar.append(dx);
    const inp = document.createElement("input");
    inp.type = "file";
    inp.hidden = true;
    inp.accept = ".drawio,application/xml";
    inp.setAttribute("aria-label", "Import .drawio");
    inp.onchange = async () => {
      try {
        const f = inp.files?.[0];
        if (!f) return;
        if (f.size > 1048576) throw Error("File exceeds 1 MiB");
        if (
          (doc.nodes.length || doc.edges.length || doc.ink.length) &&
          !confirm("Replace the populated document?")
        )
          return;
        const next = window.ozmaDrawIO.decode(await f.text());
        doc.nodes = next.nodes.slice(0, LIMIT);
        doc.edges = next.edges.slice(0, LIMIT);
        doc.ink = next.ink.slice(0, 200);
        selected = null;
        renderInspector();
        emit();
        render();
        fit();
      } catch (e) {
        err.textContent = e.message;
      } finally {
        inp.value = "";
      }
    };
    const importButton = document.createElement("button");
    importButton.type = "button";
    importButton.textContent = "Import .drawio";
    importButton.onclick = () => inp.click();
    toolbar.append(importButton, inp);
    function renderInspector() {
      inspector.replaceChildren();
      const n = doc.nodes.find((x) => x.id === selected);
      const edge = doc.edges.find((x) => x.id === selected);
      if (edge) {
        const l = document.createElement("label");
        l.textContent = "Connector label";
        const input = document.createElement("input");
        input.setAttribute("aria-label", "Connector label");
        input.value = edge.label;
        input.onchange = () => {
          edge.label = validText(input.value);
          render();
          emit();
        };
        l.append(input);
        inspector.append(l);
        if (lens) lens.inspect(inspector, edge, true);
        const del = document.createElement("button");
        del.textContent = "Delete connector";
        del.onclick = () => {
          doc.edges = doc.edges.filter((x) => x !== edge);
          selected = null;
          render();
          renderInspector();
          emit();
        };
        inspector.append(del);
        return;
      }
      if (!n) return;
      for (const [label, key, type] of [
        ["Label", "label", "text"],
        ["Fill", "fill", "color"],
        ["Width", "w", "number"],
        ["Height", "h", "number"],
      ]) {
        const l = document.createElement("label");
        l.textContent = label;
        const input = document.createElement("input");
        input.type = type;
        input.setAttribute("aria-label", label);
        input.value = n[key];
        input.addEventListener("change", () => {
          n[key] =
            key === "label"
              ? input.value
              : key === "fill"
                ? input.value
                : clamp(input.value, 25, 1000);
          render();
          emit();
        });
        l.append(input);
        inspector.append(l);
      }
      if (lens) lens.inspect(inspector, n, false);
      const del = document.createElement("button");
      del.textContent = "Delete";
      del.setAttribute("aria-label", "Delete selected node");
      del.onclick = () => {
        doc.nodes = doc.nodes.filter((x) => x !== n);
        doc.edges = doc.edges.filter((e) => e.from !== n.id && e.to !== n.id);
        selected = null;
        render();
        renderInspector();
        emit();
      };
      inspector.append(del);
    }
    svg.addEventListener("pointerdown", (e) => {
      if (e.target !== bg) return;
      const [x, y] = xy(e);
      if (["rect", "ellipse", "diamond", "sticky", "text"].includes(tool)) {
        const n = {
          id: uid(),
          type: tool,
          x: 35 + (doc.nodes.length % 4) * 205,
          y: 80 + Math.floor(doc.nodes.length / 4) * 145,
          w: 140,
          h: 90,
          label: tool === "sticky" ? "Note" : "",
          fill: tool === "sticky" ? "#fff1a8" : "#ffffff",
        };
        if (doc.nodes.length >= LIMIT) {
          err.textContent = "Node limit reached";
          return;
        }
        doc.nodes.push(n);
        selected = n.id;
        tool = "select";
        updateTools();
        emit();
        render();
        renderInspector();
      } else if (tool === "pen") {
        draft = { points: [[x, y]] };
        svg.setPointerCapture(e.pointerId);
        render();
      } else if (tool === "pan") {
        draft = { pan: true, x: e.clientX, y: e.clientY, px: pan.x, py: pan.y };
        svg.setPointerCapture(e.pointerId);
      }
    });
    svg.addEventListener("pointermove", (e) => {
      if (!draft) return;
      if (draft.pan) {
        pan.x = draft.px + e.clientX - draft.x;
        pan.y = draft.py + e.clientY - draft.y;
        render();
      } else if (draft.points) {
        if (draft.points.length < 2000) draft.points.push(xy(e));
        render();
      } else if (draft.n) {
        const q = xy(e);
        draft.n.x = draft.x + q[0] - draft.at[0];
        draft.n.y = draft.y + q[1] - draft.at[1];
        moved = true;
        render();
      }
    });
    svg.addEventListener("pointercancel", () => {
      draft = null;
      moved = false;
      render();
    });
    svg.addEventListener("pointerup", () => {
      if (draft?.points) {
        if (doc.ink.length < 200)
          doc.ink.push({ id: uid(), points: draft.points.slice(0, 2000) });
        else err.textContent = "Stroke limit reached";
        draft = null;
        render();
        emit();
      } else if (draft?.n) {
        draft = null;
        if (moved) {
          moved = false;
          emit();
        }
      } else draft = null;
    });
    function exportSVG() {
      const clone = svg.cloneNode(true),
        s = clone.querySelector("g");
      const b = stage.getBBox(),
        pad = 20;
      s.removeAttribute("transform");
      clone.querySelectorAll("rect[fill^='url']").forEach((x) => x.remove());
      clone.querySelectorAll("defs pattern").forEach((x) => x.remove());
      clone.setAttribute(
        "viewBox",
        `${b.x - pad} ${b.y - pad} ${Math.max(1, b.width + pad * 2)} ${Math.max(1, b.height + pad * 2)}`,
      );
      clone.removeAttribute("xmlns");
      return new XMLSerializer().serializeToString(clone);
    }
    updateTools();
    render();
    return { element: root, exportSVG };
  }
  window.ozmaDraw = ozmaDraw;
})();
