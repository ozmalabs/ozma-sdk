(() => {
  "use strict";
  const profiles = [
    "whiteboard",
    "flowchart",
    "architecture",
    "network",
    "database",
    "uml",
    "mindmap",
    "workflow",
    "ocelot",
    "ozagia",
    "queue",
    "studio",
  ];
  const defaults = {
    whiteboard: ["Note", "Note", "Note", "relates to", "relates to"],
    flowchart: ["Process", "Process", "Process", "flows to", "flows to"],
    architecture: ["Client", "API", "Database", "calls", "queries"],
    network: ["Client", "Router", "Server", "routes via", "connects to"],
    database: ["Table", "Table", "Table", "relates to", "relates to"],
    uml: ["Class", "Class", "Class", "associates with", "associates with"],
    mindmap: ["Topic", "Topic", "Topic", "branches to", "branches to"],
    workflow: ["Source", "Transform", "Sink", "feeds", "produces"],
    ocelot: ["Evidence", "Hypothesis", "Conclusion", "supports", "supports"],
    ozagia: ["Goal", "Plan", "Task", "plans", "includes"],
    queue: ["Producer", "Queue", "Consumer", "enqueues", "dequeues"],
    studio: ["Shot", "Clip", "Sequence", "cuts to", "contains"],
  };
  const templates = {
    whiteboard: [
      ["Idea", "rect"],
      ["Question", "sticky"],
      ["Next", "ellipse"],
    ],
    flowchart: [
      ["Start", "ellipse"],
      ["Validate", "diamond"],
      ["Finish", "rect"],
    ],
    architecture: [
      ["Web UI", "rect"],
      ["API", "rect"],
      ["Database", "cylinder"],
    ],
    network: [
      ["Client", "ellipse"],
      ["Router", "diamond"],
      ["Server", "rect"],
    ],
    database: [
      ["Customer", "rect"],
      ["Order", "rect"],
      ["Item", "rect"],
    ],
    uml: [
      ["User", "rect"],
      ["Account", "rect"],
      ["Session", "rect"],
    ],
    mindmap: [
      ["Central idea", "ellipse"],
      ["Branch A", "sticky"],
      ["Branch B", "sticky"],
    ],
    workflow: [
      ["Load", "rect"],
      ["Transform", "diamond"],
      ["Publish", "rect"],
    ],
    ocelot: [
      ["Evidence", "rect"],
      ["Hypothesis", "diamond"],
      ["Conclusion", "rect"],
    ],
    ozagia: [
      ["Goal", "ellipse"],
      ["Plan", "rect"],
      ["Task", "rect"],
    ],
    queue: [
      ["Producer", "rect"],
      ["Queue", "cylinder"],
      ["Consumer", "rect"],
    ],
    studio: [
      ["Studio Shot", "rect"],
      ["Clip", "sticky"],
      ["Sequence", "rect"],
    ],
  };
  const clone = (x) => JSON.parse(JSON.stringify(x));
  window.ozmaLenses = (toolbar, doc, emit, render, fit) => {
    doc.profile = profiles.includes(doc.profile) ? doc.profile : "whiteboard";
    const select = document.createElement("select");
    select.setAttribute("aria-label", "Workspace");
    const label = document.createElement("label");
    label.append("Workspace ");
    profiles.forEach((p) => {
      const o = document.createElement("option");
      o.value = p;
      o.textContent =
        p === "queue"
          ? "OzmaQueue"
          : p === "studio"
            ? "Ozma Studio"
            : p === "uml"
              ? "UML"
              : p === "mindmap"
                ? "Mind map"
                : p[0].toUpperCase() + p.slice(1);
      select.append(o);
    });
    select.value = doc.profile;
    label.append(select);
    toolbar.append(label);
    select.onchange = () => {
      doc.profile = select.value;
      emit();
    };
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Insert template";
    button.onclick = () => {
      if (
        (doc.nodes.length || doc.edges.length || doc.ink.length) &&
        !confirm("Replace the populated document with this workspace template?")
      )
        return;
      const specs = templates[doc.profile],
        meanings = defaults[doc.profile];
      doc.nodes = specs.map((s, i) => ({
        id: crypto.randomUUID(),
        type: ["ellipse", "diamond", "sticky"].includes(s[1]) ? s[1] : "rect",
        x: 70 + i * 210,
        y:
          doc.profile === "mindmap" && i === 1
            ? 0
            : doc.profile === "mindmap" && i === 2
              ? 200
              : 100,
        w: 150,
        h: 90,
        label: s[0],
        fill: "#ffffff",
        semantic: {
          type: meanings[i],
          resource: "",
          revision: "",
          properties: {},
        },
      }));
      doc.edges = doc.nodes.slice(1).map((n, i) => ({
        id: crypto.randomUUID(),
        from: doc.nodes[i].id,
        to: n.id,
        label: meanings[i + 3],
        semantic: {
          type: meanings[i + 3],
          resource: "",
          revision: "",
          properties: {},
        },
      }));
      doc.ink = [];
      if (doc.profile === "mindmap") {
        doc.edges[1].from = doc.nodes[0].id;
        doc.edges[1].to = doc.nodes[2].id;
      }
      emit();
      render();
      fit();
    };
    toolbar.append(button);
    function inspect(inspector, item, isEdge) {
      const sem =
        item.semantic ||
        (item.semantic = {
          type: defaults[doc.profile][isEdge ? 1 : 0],
          resource: "",
          revision: "",
          properties: {},
        });
      for (const [caption, key] of [
        ["Semantic type", "type"],
        ["Resource URI", "resource"],
        ["Revision", "revision"],
      ]) {
        const l = document.createElement("label"),
          i = document.createElement("input");
        l.textContent = caption;
        i.setAttribute("aria-label", caption);
        i.value = sem[key] || "";
        i.onchange = () => {
          sem[key] = i.value;
          render();
          emit();
        };
        l.append(i);
        inspector.append(l);
      }
      const l = document.createElement("label"),
        t = document.createElement("textarea");
      l.textContent = "Properties (JSON)";
      t.setAttribute("aria-label", "Properties (JSON)");
      t.value = JSON.stringify(sem.properties || {}, null, 2);
      t.onchange = () => {
        try {
          const v = JSON.parse(t.value);
          if (!v || Array.isArray(v) || typeof v !== "object") throw Error();
          sem.properties = v;
          emit();
        } catch {
          t.setCustomValidity("Enter a JSON object");
          t.reportValidity();
        }
      };
      l.append(t);
      inspector.append(l);
    }
    function decorate(group, item, isEdge) {
      if (isEdge || !item.semantic?.type) return;
      const b = document.createElementNS(group.namespaceURI, "text");
      b.setAttribute("class", "ozdraw-semantic-badge");
      b.setAttribute("x", "6");
      b.setAttribute("y", "14");
      b.textContent = item.semantic.type;
      group.append(b);
    }
    return { inspect, decorate };
  };
})();
