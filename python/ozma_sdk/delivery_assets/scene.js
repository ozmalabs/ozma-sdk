(function (root) {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const idPattern = /^[A-Za-z][A-Za-z0-9_.-]{0,63}$/;
  function validate(scene) {
    if (
      !scene ||
      typeof scene !== "object" ||
      Array.isArray(scene) ||
      scene.schema !== "org.ozma.scene/1" ||
      !Number.isInteger(scene.width) ||
      scene.width < 1 ||
      scene.width > 8192 ||
      !Number.isInteger(scene.height) ||
      scene.height < 1 ||
      scene.height > 8192 ||
      !Array.isArray(scene.nodes) ||
      !scene.nodes.length ||
      scene.nodes.length > 1024 ||
      Object.keys(scene).length !== 4
    )
      throw new TypeError("Invalid scene");
    const seen = new Map([[null, 0]]);
    for (const n of scene.nodes) {
      if (
        !n ||
        typeof n !== "object" ||
        typeof n.id !== "string" ||
        Object.keys(n).length !== 12 ||
        !idPattern.test(n.id) ||
        seen.has(n.id) ||
        !["rect", "ellipse", "text"].includes(n.kind) ||
        !Number.isFinite(n.x) ||
        !Number.isFinite(n.y) ||
        Math.abs(n.x) > 1e6 ||
        Math.abs(n.y) > 1e6 ||
        !Number.isInteger(n.width) ||
        n.width < 1 ||
        n.width > 8192 ||
        !Number.isInteger(n.height) ||
        n.height < 1 ||
        n.height > 8192 ||
        typeof n.color !== "string" ||
        !/^#[0-9a-fA-F]{6}$/.test(n.color) ||
        typeof n.text !== "string" ||
        [...n.text].length > 1024 ||
        !Number.isFinite(n.scale) ||
        n.scale < 0.01 ||
        n.scale > 100 ||
        !Number.isFinite(n.rotation) ||
        Math.abs(n.rotation) > 36000 ||
        !Number.isFinite(n.opacity) ||
        n.opacity < 0 ||
        n.opacity > 1 ||
        (n.parent !== null &&
          (typeof n.parent !== "string" || !seen.has(n.parent)))
      )
        throw new TypeError("Invalid scene node");
      if (seen.get(n.parent) >= 16) throw new TypeError("Scene depth");
      seen.set(n.id, seen.get(n.parent) + 1);
    }
  }
  function mount(host, scene) {
    if (!host || typeof host.appendChild !== "function")
      throw new TypeError("Invalid host");
    validate(scene);
    const svg = host.ownerDocument.createElementNS(NS, "svg"),
      elements = Object.create(null),
      states = Object.create(null);
    svg.setAttribute("viewBox", `0 0 ${scene.width} ${scene.height}`);
    svg.setAttribute("width", scene.width);
    svg.setAttribute("height", scene.height);
    svg.setAttribute("role", "img");
    svg.style.display = "block";
    for (const n of scene.nodes) {
      const g = host.ownerDocument.createElementNS(NS, "g");
      g.setAttribute("data-ozma-id", n.id);
      g.setAttribute(
        "transform",
        `translate(${n.x} ${n.y}) rotate(${n.rotation}) scale(${n.scale})`,
      );
      g.setAttribute("opacity", n.opacity);
      let el;
      if (n.kind === "text") {
        el = host.ownerDocument.createElementNS(NS, "text");
        el.setAttribute("x", 0);
        el.setAttribute("y", n.height);
        el.textContent = n.text;
      } else if (n.kind === "rect") {
        el = host.ownerDocument.createElementNS(NS, "rect");
        el.setAttribute("width", n.width);
        el.setAttribute("height", n.height);
      } else {
        el = host.ownerDocument.createElementNS(NS, "ellipse");
        el.setAttribute("cx", n.width / 2);
        el.setAttribute("cy", n.height / 2);
        el.setAttribute("rx", n.width / 2);
        el.setAttribute("ry", n.height / 2);
      }
      el.setAttribute("fill", n.color);
      g.appendChild(el);
      (n.parent ? elements[n.parent] : svg).appendChild(g);
      elements[n.id] = g;
      states[n.id] = {
        x: n.x,
        y: n.y,
        rotation: n.rotation,
        scale: n.scale,
        opacity: n.opacity,
      };
    }
    host.appendChild(svg);
    let dead = false,
      token = 0,
      frame = null,
      cancelMedia = null,
      changedNodes = 0,
      damageBounds = null,
      current = null;
    const view = host.ownerDocument.defaultView;
    function apply(changes) {
      if (dead || !changes || typeof changes !== "object") return;
      const dirty = [];
      for (const [id, s] of Object.entries(changes)) {
        if (!elements[id] || !s || typeof s !== "object" || Array.isArray(s))
          throw new TypeError("Invalid target");
        for (const [k, v] of Object.entries(s)) {
          const max = {
            x: 1e6,
            y: 1e6,
            rotation: 36000,
            opacity: 1,
            scale: 100,
          };
          if (
            !own(max, k) ||
            !Number.isFinite(v) ||
            v > max[k] ||
            v < (k === "opacity" ? 0 : k === "scale" ? 0.01 : -max[k])
          )
            throw new TypeError("Invalid property");
        }
        if (Object.keys(s).some((k) => states[id][k] !== s[k])) dirty.push(id);
      }
      // Batch layout reads on either side of all mutations.
      const bounds = dirty.map((id) => elements[id].getBoundingClientRect());
      for (const id of dirty) {
        const el = elements[id],
          v = Object.assign(states[id], changes[id]);
        if (Object.keys(changes[id]).some((k) => k !== "opacity"))
          el.setAttribute(
            "transform",
            `translate(${v.x} ${v.y}) rotate(${v.rotation}) scale(${v.scale})`,
          );
        if (own(changes[id], "opacity")) el.setAttribute("opacity", v.opacity);
      }
      for (const id of dirty) bounds.push(elements[id].getBoundingClientRect());
      changedNodes = dirty.length;
      damageBounds = null;
      if (dirty.length) {
        const x = Math.min(...bounds.map((b) => b.left)),
          y = Math.min(...bounds.map((b) => b.top));
        damageBounds = {
          x,
          y,
          width: Math.max(...bounds.map((b) => b.right)) - x,
          height: Math.max(...bounds.map((b) => b.bottom)) - y,
        };
      }
    }
    function stop() {
      token++;
      if (frame !== null) view.cancelAnimationFrame(frame);
      frame = null;
      if (cancelMedia) cancelMedia();
      cancelMedia = null;
      current = null;
    }
    function run(spec, retarget) {
      if (!root.ozmaTemporal || typeof root.ozmaTemporal.compile !== "function")
        throw new TypeError("ozmaTemporal.compile required");
      if (dead) throw new Error("Destroyed scene");
      const copy = JSON.parse(JSON.stringify(spec));
      for (const track of copy.tracks)
        if (!own(states, track.target)) throw new TypeError("Unknown target");
      if (retarget)
        for (const t of copy.tracks) {
          if (!states[t.target]) throw new TypeError("Missing scene target");
          t.from = states[t.target][t.property];
        }
      let cap = spec.fpsCap === undefined ? 0 : spec.fpsCap;
      if (!Number.isFinite(cap) || cap < 0 || cap > 240)
        throw new RangeError("Invalid fps cap");
      delete copy.fpsCap;
      const timeline = root.ozmaTemporal.compile(copy),
        media = view.matchMedia
          ? view.matchMedia("(prefers-reduced-motion: reduce)")
          : null;
      stop();
      const id = token;
      const startNow = view.performance.now();
      let last = -Infinity,
        reduced = !!(media && media.matches),
        done = false;
      function tick(now) {
        if (dead || id !== token || done) return;
        const elapsed = now - startNow;
        if (
          !cap ||
          now - last + 0.25 >= 1000 / cap ||
          elapsed >= copy.durationMs ||
          reduced
        ) {
          last = now;
          apply(timeline.changes(reduced ? copy.durationMs : elapsed, reduced));
        }
        if (!reduced && elapsed < copy.durationMs)
          frame = view.requestAnimationFrame(tick);
        else {
          done = true;
          stop();
        }
      }
      function changed(e) {
        reduced = !!e.matches;
        if (reduced && !done && id === token) {
          if (frame !== null) view.cancelAnimationFrame(frame);
          frame = null;
          apply(timeline.changes(copy.durationMs, true));
          done = true;
          stop();
        }
      }
      if (media) {
        if (media.addEventListener) {
          media.addEventListener("change", changed);
          cancelMedia = () => media.removeEventListener("change", changed);
        } else if (media.addListener) {
          media.addListener(changed);
          cancelMedia = () => media.removeListener(changed);
        }
      }
      current = { spec: copy, timeline, startNow, id };
      tick(startNow);
      return {
        stop: () => {
          if (id === token) stop();
        },
      };
    }
    return {
      apply,
      play(spec) {
        return run(spec, false);
      },
      retarget(spec) {
        return run(spec, true);
      },
      stop,
      destroy() {
        if (dead) return;
        stop();
        dead = true;
        svg.remove();
      },
      metrics() {
        return {
          changedNodes,
          damageBounds: damageBounds && { ...damageBounds },
        };
      },
    };
  }
  root.ozmaScene = { mount, validate };
})(globalThis);
