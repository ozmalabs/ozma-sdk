/* Ozma Office authoring tools. Deliberately uses DOM APIs only. */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const copy = (x) => JSON.parse(JSON.stringify(x));
  function node(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function button(label, action, cls) {
    const b = node("button", cls || "ozd-button", label);
    b.type = "button";
    b.addEventListener("click", action);
    return b;
  }
  function freshSlide(n) {
    return {
      title: "Slide " + n,
      body: "Add your ideas here.",
      background: "#f8fafc",
      accent: "#4f46e5",
    };
  }
  function svgEl(name, attrs) {
    const e = document.createElementNS(NS, name);
    Object.keys(attrs || {}).forEach((k) =>
      e.setAttribute(k, String(attrs[k])),
    );
    return e;
  }
  function setup(container, cls) {
    container.replaceChildren();
    container.classList.add(cls);
    const root = node("div", "ozd-root");
    container.append(root);
    return root;
  }
  function emit(data, change) {
    if (typeof change === "function") change(copy(data));
  }
  window.ozmaSlides = function (container, data, change, bind) {
    const defaultEntrance = {
      schema: "org.ozma.temporal/1",
      durationMs: 240,
      easing: "smoothstep",
      tracks: [
        { target: "title", property: "y", from: 12, to: 0 },
        { target: "body", property: "y", from: 20, to: 0 },
        { target: "body", property: "opacity", from: 0.35, to: 1 },
      ],
    };
    let cancelEntrance, cancelPreview;
    let doc =
      data && Array.isArray(data.slides)
        ? copy(data)
        : { version: 1, theme: "indigo", slides: [freshSlide(1)] };
    if (!doc.slides.length) doc.slides.push(freshSlide(1));
    let selected = 0,
      presenting = false,
      page;
    const root = setup(container, "ozd-slides");
    const toolbar = node("div", "ozd-toolbar"),
      workspace = node("div", "ozd-slide-workspace"),
      rail = node("aside", "ozd-rail"),
      stage = node("main", "ozd-stage");
    stage.tabIndex = -1;
    root.append(toolbar, workspace);
    workspace.append(rail, stage);
    const themes = {
      indigo: ["#f8fafc", "#4f46e5"],
      ocean: ["#ecfeff", "#0891b2"],
      sunset: ["#fff7ed", "#ea580c"],
      mono: ["#f3f4f6", "#374151"],
    };
    const motionFor = (slide) => {
      const motion = slide.motion;
      if (
        !motion ||
        !["none", "fade", "lift"].includes(motion.effect) ||
        !Number.isInteger(motion.durationMs) ||
        motion.durationMs < 50 ||
        motion.durationMs > 5000 ||
        !["smoothstep", "linear"].includes(motion.easing)
      )
        return { effect: "lift", durationMs: 240, easing: "smoothstep" };
      return motion;
    };
    const motionSpec = (motion) => {
      const tracks = [];
      if (motion.effect === "lift") {
        tracks.push(
          { target: "title", property: "y", from: 12, to: 0 },
          { target: "body", property: "y", from: 20, to: 0 },
        );
      }
      if (motion.effect === "fade") {
        tracks.push(
          { target: "title", property: "opacity", from: 0, to: 1 },
          { target: "body", property: "opacity", from: 0, to: 1 },
        );
      } else if (motion.effect === "lift") {
        tracks.push({ target: "body", property: "opacity", from: 0.35, to: 1 });
      }
      return {
        schema: "org.ozma.temporal/1",
        durationMs: motion.durationMs,
        easing: motion.easing,
        tracks: tracks.length ? tracks : defaultEntrance.tracks,
      };
    };
    const update = () => {
      emit(doc, change);
      render();
    };
    const supported = (operation) =>
      typeof bind === "function" &&
      typeof bind.supports === "function" &&
      bind.supports(operation);
    function duplicateSlide() {
      doc.slides.splice(selected + 1, 0, copy(doc.slides[selected]));
      selected++;
      update();
    }
    function deleteSlide() {
      if (doc.slides.length <= 1) return;
      doc.slides.splice(selected, 1);
      selected = Math.min(selected, doc.slides.length - 1);
      update();
    }
    const slideActions = new Map();
    function navigate(direction) {
      selected = Math.max(
        0,
        Math.min(doc.slides.length - 1, selected + direction),
      );
      render();
    }
    function render() {
      cancelEntrance?.();
      cancelPreview?.();
      cancelPreview = undefined;
      cancelEntrance = undefined;
      toolbar.replaceChildren();
      toolbar.append(
        node("strong", "ozd-brand", "Slides"),
        button(
          "＋ Add slide",
          bind("insert-slide-after", () => {
            doc.slides.splice(
              selected + 1,
              0,
              freshSlide(doc.slides.length + 1),
            );
            selected++;
            update();
          }),
        ),
        button("←", () => navigate(-1), "ozd-button"),
        button("→", () => navigate(1), "ozd-button"),
        button(
          "Present",
          bind("toggle-presentation", () => {
            presenting = !presenting;
            render();
            if (presenting) stage.focus();
          }),
          "ozd-button ozd-primary",
        ),
      );
      [
        ["Duplicate slide", "duplicate-slide", duplicateSlide],
        ["Move earlier", "move-slide-earlier", () => move(-1)],
        ["Move later", "move-slide-later", () => move(1)],
        ["Delete slide", "delete-slide", deleteSlide],
      ].forEach(([label, operation, action]) => {
        if (supported(operation)) {
          const invoke = bind(operation, () => {
            if (!presenting) action();
          });
          slideActions.set(operation, invoke);
          toolbar.append(button(label, invoke, "ozd-button"));
        }
      });
      const theme = node("label", "ozd-label", "Theme");
      const sel = node("select", "ozd-select");
      [
        ["indigo", "Indigo"],
        ["ocean", "Ocean"],
        ["sunset", "Sunset"],
        ["mono", "Mono"],
      ].forEach(([v, t]) => {
        let o = node("option", "", t);
        o.value = v;
        sel.append(o);
      });
      sel.value = doc.theme || "indigo";
      sel.addEventListener("change", () => {
        doc.theme = sel.value;
        doc.slides.forEach((s) => {
          s.background = themes[sel.value][0];
          s.accent = themes[sel.value][1];
        });
        update();
      });
      theme.append(sel);
      toolbar.append(theme);
      rail.replaceChildren();
      doc.slides.forEach((s, i) => {
        const item = node(
          "div",
          "ozd-thumb" + (i === selected ? " selected" : ""),
        );
        const t = node(
          "div",
          "ozd-thumb-title",
          i + 1 + ". " + (s.title || "Untitled"),
        );
        item.append(
          t,
          button(
            "Select",
            () => {
              selected = i;
              render();
            },
            "ozd-thumb-select",
          ),
        );
        rail.append(item);
      });
      stage.replaceChildren();
      stage.classList.toggle("presenting", presenting);
      if (presenting) {
        stage.append(
          button("‹ Previous", () => move(-1)),
          button("Exit presentation", () => {
            presenting = false;
            render();
          }),
          button("Next ›", () => move(1)),
        );
      }
      const s = doc.slides[selected];
      const card = node("article", "ozd-slide");
      card.style.setProperty("--slide-bg", s.background || "#f8fafc");
      card.style.setProperty("--slide-accent", s.accent || "#4f46e5");
      if (presenting) {
        card.append(
          node("h1", "ozd-present-title", s.title || ""),
          node("p", "ozd-present-body", s.body || ""),
        );
        stage.append(card);
        const motion = s.motion ? motionFor(s) : null;
        const spec =
          motion && motion.effect === "none"
            ? null
            : motion
              ? motionSpec(motion)
              : defaultEntrance;
        if (spec)
          cancelEntrance = globalThis.ozmaTemporal.play(spec, {
            title: card.firstElementChild,
            body: card.lastElementChild,
          });
        return;
      }
      const top = node("div", "ozd-slide-tools");
      top.append(
        node(
          "span",
          "ozd-muted",
          "Slide " + (selected + 1) + " of " + doc.slides.length,
        ),
        ...(!supported("delete-slide")
          ? [
              button("Delete slide", deleteSlide, "ozd-button ozd-danger"),
              button("Move up", () => move(-1)),
              button("Move down", () => move(1)),
            ]
          : []),
      );
      stage.append(top);
      const title = node("input", "ozd-title-input");
      title.value = s.title || "";
      title.setAttribute("aria-label", "Slide title");
      title.addEventListener("input", () => {
        s.title = title.value;
        emit(doc, change);
      });
      const body = node("textarea", "ozd-body-input");
      body.value = s.body || "";
      body.setAttribute("aria-label", "Slide body");
      body.addEventListener("input", () => {
        s.body = body.value;
        emit(doc, change);
      });
      const colors = node("div", "ozd-colors");
      colors.append(
        colorField("Background", s.background || "#f8fafc", (v) => {
          s.background = v;
          update();
        }),
        colorField("Accent", s.accent || "#4f46e5", (v) => {
          s.accent = v;
          update();
        }),
      );
      card.append(title, body, colors);
      stage.append(card);
      const motion = motionFor(s);
      const controls = node("fieldset", "ozd-motion-controls");
      controls.append(node("legend", "", "Slide entrance"));
      const effectLabel = node("label", "ozd-label", "Effect");
      const effect = node("select", "ozd-select");
      effect.setAttribute("aria-label", "Slide entrance effect");
      [
        ["none", "None"],
        ["fade", "Fade"],
        ["lift", "Lift"],
      ].forEach(([v, label]) => {
        const option = node("option", "", label);
        option.value = v;
        effect.append(option);
      });
      effect.value = motion.effect;
      effectLabel.append(effect);
      const durationLabel = node("label", "ozd-label", "Duration (ms)");
      const duration = node("input", "ozd-select");
      duration.type = "number";
      duration.min = "50";
      duration.max = "5000";
      duration.step = "1";
      duration.value = String(motion.durationMs);
      duration.setAttribute("aria-label", "Duration (ms)");
      durationLabel.append(duration);
      const easingLabel = node("label", "ozd-label", "Easing");
      const easing = node("select", "ozd-select");
      easing.setAttribute("aria-label", "Slide entrance easing");
      [
        ["smoothstep", "Smoothstep"],
        ["linear", "Linear"],
      ].forEach(([v, label]) => {
        const option = node("option", "", label);
        option.value = v;
        easing.append(option);
      });
      easing.value = motion.easing;
      easingLabel.append(easing);
      const scrubLabel = node("label", "ozd-label", "Preview time");
      const scrub = node("input", "ozd-select");
      scrub.type = "range";
      scrub.min = "0";
      scrub.max = "1000";
      scrub.step = "1";
      scrub.value = "0";
      scrub.setAttribute("aria-label", "Preview entrance progress");
      scrubLabel.append(scrub);
      const previewStatus = node("output", "ozd-muted", "Preview: 0%");
      let previewTitle, previewBody;
      const previewTargets = () => {
        if (!previewTitle || !previewBody) {
          previewTitle = node("h2", "ozd-present-title", s.title || "");
          previewBody = node("p", "ozd-present-body", s.body || "");
          const pane = node("div", "ozd-motion-preview");
          pane.setAttribute("aria-hidden", "true");
          pane.append(previewTitle, previewBody);
          controls.append(pane);
        }
        previewTitle.textContent = s.title || "";
        previewBody.textContent = s.body || "";
        return { title: previewTitle, body: previewBody };
      };
      const preview = () => {
        cancelPreview?.();
        cancelPreview = undefined;
        if (!duration.validity.valid || !duration.value) return;
        const current = {
          effect: effect.value,
          durationMs: Number(duration.value),
          easing: easing.value,
        };
        previewStatus.value =
          "Preview: " + Math.round(Number(scrub.value) / 10) + "%";
        previewStatus.textContent = previewStatus.value;
        const targets = previewTargets();
        for (const el of Object.values(targets)) {
          el.style.opacity = "1";
          el.style.transform = "";
        }
        if (current.effect === "none") {
          targets.title.style.opacity = "1";
          targets.title.style.transform = "";
          targets.body.style.opacity = "1";
          targets.body.style.transform = "";
          return;
        }
        const sampled = globalThis.ozmaTemporal
          .compile(motionSpec(current))
          .sample((current.durationMs * Number(scrub.value)) / 1000);
        for (const [name, props] of Object.entries(sampled)) {
          const el = targets[name];
          if (props.opacity !== undefined)
            el.style.opacity = String(props.opacity);
          if (props.y !== undefined)
            el.style.transform = `translate(0px, ${props.y}px) rotate(0deg) scale(1)`;
        }
      };
      const authored = () => {
        const durationMs = Number(duration.value);
        if (
          !Number.isInteger(durationMs) ||
          durationMs < 50 ||
          durationMs > 5000
        ) {
          duration.setCustomValidity("Enter a whole number from 50 to 5000.");
          duration.reportValidity();
          return;
        }
        duration.setCustomValidity("");
        s.motion = { effect: effect.value, durationMs, easing: easing.value };
        emit(doc, change);
        preview();
      };
      effect.addEventListener("change", authored);
      duration.addEventListener("change", authored);
      easing.addEventListener("change", authored);
      scrub.addEventListener("input", preview);
      controls.append(
        effectLabel,
        durationLabel,
        easingLabel,
        scrubLabel,
        previewStatus,
        button("Play preview", () => {
          if (!duration.validity.valid || !duration.value) return;
          const current = {
            effect: effect.value,
            durationMs: Number(duration.value),
            easing: easing.value,
          };
          const targets = previewTargets();
          if (current.effect === "none") return preview();
          const spec = motionSpec(current);
          cancelPreview?.();
          scrub.value = "0";
          preview();
          cancelPreview = globalThis.ozmaTemporal.play(spec, targets);
        }),
      );
      stage.append(controls);
    }
    function colorField(label, value, fn) {
      const l = node("label", "ozd-color-label", label);
      const i = node("input", "ozd-color");
      i.type = "color";
      i.value = value;
      i.setAttribute("aria-label", label);
      i.addEventListener("input", () => fn(i.value));
      l.append(i);
      return l;
    }
    function move(d) {
      if (presenting) {
        selected = (selected + d + doc.slides.length) % doc.slides.length;
        render();
        stage.focus();
        return;
      }
      const j = selected + d;
      if (j < 0 || j >= doc.slides.length) return;
      [doc.slides[j], doc.slides[selected]] = [
        doc.slides[selected],
        doc.slides[j],
      ];
      selected = j;
      update();
    }
    function keys(e) {
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "d" &&
        !presenting &&
        !(
          e.target.closest &&
          e.target.closest("input, textarea, select, [contenteditable='true']")
        ) &&
        supported("duplicate-slide")
      ) {
        e.preventDefault();
        slideActions.get("duplicate-slide")();
        return;
      }
      if (presenting && e.key === "ArrowRight") {
        e.preventDefault();
        move(1);
      }
      if (presenting && e.key === "ArrowLeft") {
        e.preventDefault();
        move(-1);
      }
      if (e.key === "Escape" && presenting) {
        presenting = false;
        render();
      }
    }
    container.addEventListener("keydown", keys);
    render();
    return {
      getData: () => copy(doc),
      destroy: () => {
        cancelEntrance?.();
        container.removeEventListener("keydown", keys);
      },
    };
  };
  window.ozmaCanvas = function (container, data, change, bind) {
    let doc =
      data && Array.isArray(data.items)
        ? copy(data)
        : { version: 1, items: [] };
    let selected = null,
      tool = "rect",
      color = "#4f46e5",
      undo = [];
    const root = setup(container, "ozd-canvas"),
      bar = node("div", "ozd-toolbar"),
      body = node("div", "ozd-canvas-layout"),
      side = node("aside", "ozd-inspector"),
      board = node("main", "ozd-board");
    root.append(bar, body);
    body.append(board, side);
    const remember = () => {
      undo.push({ doc: copy(doc), selected });
      if (undo.length > 40) undo.shift();
    };
    const changed = () => {
      emit(doc, change);
      render();
    };
    function safe(it) {
      it.x = Number.isFinite(+it.x) ? Math.max(0, Math.min(900, +it.x)) : 0;
      it.y = Number.isFinite(+it.y) ? Math.max(0, Math.min(600, +it.y)) : 0;
      it.w = Number.isFinite(+it.w) ? Math.max(1, Math.min(900, +it.w)) : 190;
      it.h = Number.isFinite(+it.h) ? Math.max(1, Math.min(600, +it.h)) : 105;
      if (!["rect", "ellipse", "text"].includes(it.type)) it.type = "rect";
      if (!/^#[0-9a-f]{6}$/i.test(it.fill || "")) it.fill = color;
      it.text = String(it.text || "");
    }
    doc.items.forEach(safe);
    const marked = new Set();
    function item(type, x, y) {
      return {
        id:
          "shape-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
        type,
        x,
        y,
        w: 190,
        h: 105,
        text: type === "text" ? "Double-click to edit" : "",
        fill: color,
        visible: true,
      };
    }
    function add(type) {
      remember();
      const it = item(
        type,
        90 + (doc.items.length % 5) * 24,
        80 + (doc.items.length % 5) * 24,
      );
      doc.items.push(it);
      selected = it.id;
      tool = "select";
      changed();
    }
    function render() {
      bar.replaceChildren(node("strong", "ozd-brand", "Canvas"));
      [
        ["Select", "select"],
        ["Rectangle", "rect"],
        ["Ellipse", "ellipse"],
        ["Text", "text"],
      ].forEach(([n, t]) =>
        bar.append(
          button(
            n,
            bind(
              {
                rect: "add-rectangle",
                ellipse: "add-ellipse",
                text: "add-text",
              }[t],
              () => {
                tool = t;
                if (t !== "select") add(t);
                else render();
              },
            ),
            tool === t ? "ozd-button ozd-active" : "ozd-button",
          ),
        ),
      );
      bar.append(
        button(
          "Undo",
          () => {
            if (undo.length) {
              const previous = undo.pop();
              doc = previous.doc;
              selected = doc.items.some((it) => it.id === previous.selected)
                ? previous.selected
                : null;
              changed();
            }
          },
          "ozd-button",
        ),
        button(
          "Export SVG",
          bind("download-svg", exportSvg),
          "ozd-button ozd-primary",
        ),
      );
      {
        const operationButtons = [
          ["duplicate-shape", "Duplicate shape", duplicateSelected],
          ["bring-to-front", "Bring to front", () => moveSelectedToEdge(true)],
          ["send-to-back", "Send to back", () => moveSelectedToEdge(false)],
        ];
        operationButtons.forEach(([operation, label, action]) => {
          if (bind.supports(operation))
            bar.append(button(label, bind(operation, action), "ozd-button"));
        });
      }
      board.replaceChildren();
      if (bind.supports("align-shapes")) {
        const ids = () =>
          doc.items
            .filter((it) => it.visible !== false && marked.has(it.id))
            .map((it) => it.id);
        for (const [type, label] of [
          ["align-shapes", "Align left edges"],
          ["align-top", "Align top edges"],
          ["align-bottom", "Align bottom edges"],
          ["align-right-edges", "Align right edges"],
          ["distribute-horizontal", "Distribute horizontally"],
        ])
          if (bind.supports(type))
            bar.append(
              button(
                label,
                bind(
                  type,
                  (keys) => {
                    if (type === "distribute-horizontal" && keys.length < 3)
                      return;
                    const next = ozmaShapeEdit(doc, { type, ids: keys });
                    remember();
                    doc = next;
                    changed();
                  },
                  ids,
                ),
                "ozd-button",
              ),
            );
      }
      const svg = svgEl("svg", {
        viewBox: "0 0 900 600",
        role: "img",
        "aria-label": "Drawing canvas",
      });
      svg.classList.add("ozd-svg");
      const bg = svgEl("rect", {
        x: 0,
        y: 0,
        width: 900,
        height: 600,
        fill: "#ffffff",
      });
      svg.append(bg);
      doc.items.forEach((it) => {
        if (it.visible === false) return;
        let g = svgEl("g", {
          transform: "translate(" + it.x + " " + it.y + ")",
          tabindex: 0,
          role: "button",
          "aria-label": it.type + " layer",
        });
        g.classList.add("ozd-shape");
        if (it.id === selected) g.classList.add("ozd-selected");
        let shape;
        if (it.type === "ellipse")
          shape = svgEl("ellipse", {
            cx: it.w / 2,
            cy: it.h / 2,
            rx: it.w / 2,
            ry: it.h / 2,
            fill: it.fill || color,
          });
        else if (it.type === "text") {
          shape = svgEl("rect", {
            x: 0,
            y: 0,
            width: it.w,
            height: it.h,
            fill: "transparent",
            stroke: it.id === selected ? "#4f46e5" : "transparent",
          });
          let tx = svgEl("text", {
            x: 8,
            y: 28,
            fill: it.fill || "#111827",
            "font-size": 22,
          });
          tx.textContent = it.text || "Text";
          g.append(shape, tx);
        } else
          shape = svgEl("rect", {
            x: 0,
            y: 0,
            width: it.w,
            height: it.h,
            rx: 8,
            fill: it.fill || color,
          });
        if (it.type !== "text") g.append(shape);
        g.addEventListener("pointerdown", (e) => {
          if (tool !== "select") return;
          selected = it.id;
          remember();
          side.replaceChildren();
          const p = svg.createSVGPoint();
          p.x = e.clientX;
          p.y = e.clientY;
          const start = p.matrixTransform(svg.getScreenCTM().inverse()),
            ox = it.x,
            oy = it.y;
          g.setPointerCapture(e.pointerId);
          g.onpointermove = (ev) => {
            const q = svg.createSVGPoint();
            q.x = ev.clientX;
            q.y = ev.clientY;
            const z = q.matrixTransform(svg.getScreenCTM().inverse());
            it.x = Math.max(0, ox + z.x - start.x);
            it.y = Math.max(0, oy + z.y - start.y);
            g.setAttribute("transform", "translate(" + it.x + " " + it.y + ")");
          };
          g.onpointerup = () => {
            g.onpointermove = null;
            emit(doc, change);
            render();
          };
        });
        g.addEventListener("pointercancel", () => {
          g.onpointermove = null;
          emit(doc, change);
          render();
        });
        g.addEventListener("dblclick", () => {
          if (it.type === "text") {
            const v = window.prompt("Text", it.text || "");
            if (v !== null) {
              remember();
              it.text = v;
              changed();
            }
          }
        });
        svg.append(g);
      });
      board.append(svg);
      side.replaceChildren(node("h2", "ozd-inspector-title", "Layers"));
      const picked = doc.items.find((x) => x.id === selected);
      if (picked) {
        side.append(node("p", "ozd-muted", picked.type + " selected"));
        if (picked.type === "text") {
          const text = node("textarea", "ozd-body-input");
          text.value = picked.text || "";
          text.setAttribute("aria-label", "Text");
          text.addEventListener("input", () => {
            picked.text = text.value;
            emit(doc, change);
          });
          side.append(text);
        }
        side.append(
          colorField("Fill", picked.fill || color, (v) => {
            remember();
            picked.fill = v;
            changed();
          }),
          button(
            "Delete layer",
            () => {
              remember();
              doc.items = doc.items.filter((x) => x.id !== selected);
              selected = null;
              changed();
            },
            "ozd-button ozd-danger",
          ),
        );
      }
      const list = node("div", "ozd-layer-list");
      doc.items.forEach((it, i) => {
        const row = node("div", "ozd-layer-row");
        if (bind.supports("align-shapes")) {
          const check = node("input");
          check.type = "checkbox";
          check.checked = marked.has(it.id);
          check.disabled = it.visible === false;
          check.setAttribute(
            "aria-label",
            `Select layer ${i + 1} for alignment`,
          );
          check.onchange = () =>
            check.checked ? marked.add(it.id) : marked.delete(it.id);
          row.append(check);
        }
        row.append(
          button(
            it.type + " " + (i + 1),
            () => {
              selected = it.id;
              render();
            },
            "ozd-layer-name",
          ),
          button(
            it.visible === false ? "Show" : "Hide",
            () => {
              remember();
              it.visible = it.visible === false;
              changed();
            },
            "ozd-button",
          ),
          button("↑", () => reorder(i, -1), "ozd-button"),
          button("↓", () => reorder(i, 1), "ozd-button"),
        );
        list.append(row);
      });
      side.append(list);
    }
    function reorder(i, d) {
      const j = i + d;
      if (j < 0 || j >= doc.items.length) return;
      remember();
      [doc.items[i], doc.items[j]] = [doc.items[j], doc.items[i]];
      changed();
    }
    function duplicateSelected() {
      const picked = doc.items.find((it) => it.id === selected);
      if (!picked) return;
      remember();
      const duplicate = copy(picked);
      duplicate.id =
        "shape-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7);
      duplicate.x = Math.min(900 - duplicate.w, duplicate.x + 20);
      duplicate.y = Math.min(600 - duplicate.h, duplicate.y + 20);
      doc.items.push(duplicate);
      selected = duplicate.id;
      changed();
    }
    function moveSelectedToEdge(front) {
      const index = doc.items.findIndex((it) => it.id === selected);
      if (
        index < 0 ||
        (front && index === doc.items.length - 1) ||
        (!front && index === 0)
      )
        return;
      remember();
      const [picked] = doc.items.splice(index, 1);
      if (front) doc.items.push(picked);
      else doc.items.unshift(picked);
      changed();
    }
    function colorField(label, value, fn) {
      const l = node("label", "ozd-color-label", label),
        i = node("input", "ozd-color");
      i.type = "color";
      i.value = value;
      i.setAttribute("aria-label", label);
      i.addEventListener("input", () => fn(i.value));
      l.append(i);
      return l;
    }
    function exportSvg() {
      const out = svgEl("svg", { viewBox: "0 0 900 600" });
      out.append(svgEl("rect", { width: 900, height: 600, fill: "#fff" }));
      doc.items
        .filter((x) => x.visible !== false)
        .forEach((it) => {
          safe(it);
          const g = svgEl("g", {
            transform: "translate(" + it.x + " " + it.y + ")",
          });
          if (it.type === "ellipse")
            g.append(
              svgEl("ellipse", {
                cx: it.w / 2,
                cy: it.h / 2,
                rx: it.w / 2,
                ry: it.h / 2,
                fill: it.fill,
              }),
            );
          else if (it.type === "text") {
            let t = svgEl("text", {
              x: 8,
              y: 28,
              fill: it.fill,
              "font-size": 22,
            });
            t.textContent = it.text || "Text";
            g.append(t);
          } else
            g.append(
              svgEl("rect", {
                width: it.w,
                height: it.h,
                rx: 8,
                fill: it.fill,
              }),
            );
          out.append(g);
        });
      const a = node("a");
      a.href = URL.createObjectURL(
        new Blob([new XMLSerializer().serializeToString(out)], {
          type: "image/svg+xml",
        }),
      );
      a.download = "ozma-canvas.svg";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }
    render();
    return { getData: () => copy(doc) };
  };
})();
