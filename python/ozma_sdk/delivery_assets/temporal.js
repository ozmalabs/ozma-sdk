(function (root) {
  "use strict";
  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  function validate(spec) {
    if (
      !spec ||
      typeof spec !== "object" ||
      Array.isArray(spec) ||
      Object.keys(spec).sort().join(",") !==
        "durationMs,easing,schema,tracks" ||
      spec.schema !== "org.ozma.temporal/1" ||
      !Number.isInteger(spec.durationMs) ||
      spec.durationMs < 1 ||
      spec.durationMs > 60000 ||
      !["linear", "smoothstep"].includes(spec.easing) ||
      !Array.isArray(spec.tracks) ||
      spec.tracks.length < 1 ||
      spec.tracks.length > 256
    )
      throw new TypeError("Invalid temporal spec");
    const seen = new Set();
    for (const t of spec.tracks) {
      if (
        !t ||
        typeof t !== "object" ||
        Array.isArray(t) ||
        Object.keys(t).sort().join(",") !== "from,property,target,to" ||
        typeof t.target !== "string" ||
        !/^[A-Za-z][A-Za-z0-9_.-]{0,63}$/.test(t.target) ||
        !["x", "y", "opacity", "scale", "rotation"].includes(t.property) ||
        !Number.isFinite(t.from) ||
        !Number.isFinite(t.to)
      )
        throw new TypeError("Invalid temporal track");
      const limits = {
        x: 1e6,
        y: 1e6,
        rotation: 36000,
        opacity: 1,
        scale: 100,
      };
      const min =
        t.property === "opacity"
          ? 0
          : t.property === "scale"
            ? 0.01
            : -limits[t.property];
      const max = t.property === "opacity" ? 1 : limits[t.property];
      if (t.from < min || t.from > max || t.to < min || t.to > max)
        throw new RangeError("Temporal value out of range");
      const key = t.target + "\0" + t.property;
      if (seen.has(key)) throw new TypeError("Duplicate temporal track");
      seen.add(key);
    }
  }
  function values(spec, elapsed, reduced) {
    if (!Number.isFinite(elapsed))
      throw new TypeError("elapsedMs must be finite");
    const p = reduced ? 1 : Math.max(0, Math.min(1, elapsed / spec.durationMs));
    const q = spec.easing === "smoothstep" ? p * p * (3 - 2 * p) : p;
    const out = {};
    for (const t of spec.tracks) {
      if (!own(out, t.target)) out[t.target] = {};
      out[t.target][t.property] = p === 1 ? t.to : t.from + (t.to - t.from) * q;
    }
    return out;
  }
  function compile(spec) {
    validate(spec);
    spec = { ...spec, tracks: spec.tracks.map((t) => ({ ...t })) };
    let previous = null;
    return {
      sample(elapsedMs, reduced = false) {
        return values(spec, elapsedMs, reduced);
      },
      changes(elapsedMs, reduced = false) {
        const now = values(spec, elapsedMs, reduced),
          out = {};
        for (const target of Object.keys(now))
          for (const prop of Object.keys(now[target])) {
            if (
              !previous ||
              !own(previous[target] || {}, prop) ||
              previous[target][prop] !== now[target][prop]
            ) {
              out[target] = { ...now[target] };
              break;
            }
          }
        previous = now;
        return out;
      },
    };
  }
  function play(spec, elements) {
    const timeline = compile(spec),
      view = root,
      raf = view.requestAnimationFrame.bind(view),
      caf = view.cancelAnimationFrame.bind(view);
    const media = view.matchMedia
      ? view.matchMedia("(prefers-reduced-motion: reduce)")
      : null;
    let cancelled = false,
      disposed = false,
      frame = null,
      start = null,
      reduced = !!(media && media.matches);
    const duration = spec.durationMs;
    const mounted = Object.create(null);
    for (const t of spec.tracks) {
      if (
        !own(elements, t.target) ||
        !elements[t.target] ||
        !elements[t.target].style
      )
        throw new TypeError("Missing target element: " + t.target);
      mounted[t.target] = elements[t.target];
    }
    function apply(changes) {
      for (const target of Object.keys(changes)) {
        const el = mounted[target],
          s = changes[target];
        if (own(s, "opacity") && el.style.opacity !== String(s.opacity))
          el.style.opacity = String(s.opacity);
        if (["x", "y", "rotation", "scale"].some((k) => own(s, k))) {
          const transform = `translate(${s.x ?? 0}px, ${s.y ?? 0}px) rotate(${s.rotation ?? 0}deg) scale(${s.scale ?? 1})`;
          if (el.style.transform !== transform) el.style.transform = transform;
        }
      }
    }
    function tick(ts) {
      if (cancelled) return;
      if (start === null) start = ts;
      const elapsed = ts - start;
      apply(timeline.changes(elapsed, reduced));
      if (!reduced && elapsed < duration) frame = raf(tick);
      else {
        cancelled = true;
        disposeListener();
      }
    }
    function disposeListener() {
      if (disposed) return;
      disposed = true;
      if (media) {
        if (media.removeEventListener)
          media.removeEventListener("change", onChange);
        else if (media.removeListener) media.removeListener(onChange);
      }
    }
    function onChange(e) {
      reduced = !!e.matches;
      if (reduced && !cancelled) {
        if (frame !== null) caf(frame);
        frame = null;
        apply(timeline.changes(duration, true));
        cancelled = true;
        disposeListener();
      }
    }
    if (media) {
      if (media.addEventListener) media.addEventListener("change", onChange);
      else if (media.addListener) media.addListener(onChange);
    }
    apply(timeline.changes(0, reduced));
    if (reduced) {
      cancelled = true;
      disposeListener();
    } else frame = raf(tick);
    return function cancel() {
      if (disposed) return;
      cancelled = true;
      if (frame !== null) caf(frame);
      frame = null;
      disposeListener();
    };
  }
  root.ozmaTemporal = { compile, play };
})(globalThis);
