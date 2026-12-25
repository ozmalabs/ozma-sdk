// Admitted segments use absolute offsets. A delayed frame applies every missed endpoint.
(function (root) {
  "use strict";
  function mount(host, record, { fpsCap = 0 } = {}) {
    if (!Number.isFinite(fpsCap) || fpsCap < 0 || fpsCap > 240)
      throw new RangeError("Invalid cadence");
    const segments = record.segments.map(([start, spec]) => ({
      start,
      end: start + spec.durationMs,
      player: root.ozmaTemporal.compile(spec),
    }));
    const view = root.ozmaScene.mount(host, record.scene);
    const media = root.matchMedia("(prefers-reduced-motion: reduce)");
    let budgetMs = 0,
      stepMs = 0,
      previous = null;
    let frame = null,
      index = 0,
      last = -Infinity,
      active = true,
      epoch = performance.now();
    function stop() {
      active = false;
      media.removeEventListener("change", preference);
      if (frame !== null) cancelAnimationFrame(frame);
      view.stop();
    }
    function preference() {
      if (media.matches && active) {
        cancelAnimationFrame(frame);
        tick(performance.now());
      }
    }
    function tick(now) {
      if (!active) return;
      const elapsed = media.matches ? Infinity : Math.max(0, now - epoch);
      // Estimate display cadence from animation callbacks; skip work when a paint update overruns it.
      if (previous !== null && now > previous && now - previous < 100)
        stepMs = stepMs
          ? stepMs * 0.8 + (now - previous) * 0.2
          : now - previous;
      previous = now;
      const period = Math.max(
        fpsCap ? 1000 / fpsCap : 0,
        stepMs && budgetMs > stepMs * 0.75 ? 2 * stepMs : 0,
      );
      if (now - last + 0.25 >= period || elapsed >= segments.at(-1).end) {
        const began = performance.now();
        const changes = Object.create(null);
        while (index < segments.length) {
          const segment = segments[index];
          if (elapsed < segment.start) break;
          const delta = segment.player.changes(
            Math.min(segment.end, elapsed) - segment.start,
            media.matches,
          );
          for (const [id, state] of Object.entries(delta))
            changes[id] = { ...changes[id], ...state };
          if (elapsed < segment.end) break;
          index++;
        }
        if (Object.keys(changes).length) view.apply(changes);
        budgetMs = budgetMs * 0.75 + (performance.now() - began) * 0.25;
        last = now;
      }
      if (index === segments.length) stop();
      else frame = requestAnimationFrame(tick);
    }
    if (segments.length) {
      media.addEventListener("change", preference);
      tick(epoch);
    }
    return {
      metrics: view.metrics,
      stop,
      retarget(spec) {
        stop();
        return view.retarget(spec);
      },
      destroy() {
        stop();
        view.destroy();
      },
    };
  }
  root.ozmaSceneSequence = { mount };
})(globalThis);
