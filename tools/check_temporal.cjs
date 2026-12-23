"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(
  require("node:path").join(
    __dirname,
    "../python/ozma_sdk/delivery_assets/temporal.js",
  ),
  "utf8",
);

function fixture(initialReduced = false) {
  const pending = new Map();
  let id = 0;
  const listeners = new Set();
  const media = {
    matches: initialReduced,
    addEventListener(_name, fn) {
      listeners.add(fn);
    },
    removeEventListener(_name, fn) {
      listeners.delete(fn);
    },
    set(value) {
      this.matches = value;
      for (const fn of [...listeners]) fn({ matches: value });
    },
  };
  const context = {
    requestAnimationFrame(fn) {
      pending.set(++id, fn);
      return id;
    },
    cancelAnimationFrame(n) {
      pending.delete(n);
    },
    matchMedia() {
      return media;
    },
  };
  context.globalThis = context;
  vm.runInNewContext(source, context);
  return {
    api: context.ozmaTemporal,
    media,
    pending,
    step(ts) {
      const [n, fn] = pending.entries().next().value || [];
      assert.notEqual(n, undefined, "expected a scheduled frame");
      pending.delete(n);
      fn(ts);
    },
  };
}
const spec = (
  tracks = [{ target: "box", property: "x", from: 0, to: 100 }],
  extra = {},
) => ({
  schema: "org.ozma.temporal/1",
  durationMs: 100,
  easing: "linear",
  tracks,
  ...extra,
});

{
  const { api } = fixture();
  const c = api.compile(
    spec([
      { target: "a", property: "x", from: -5, to: 5 },
      { target: "b", property: "opacity", from: 0, to: 1 },
    ]),
  );
  assert.deepEqual(JSON.parse(JSON.stringify(c.sample(50))), {
    a: { x: 0 },
    b: { opacity: 0.5 },
  });
  assert.deepEqual(JSON.parse(JSON.stringify(c.sample(-1))), {
    a: { x: -5 },
    b: { opacity: 0 },
  });
  assert.deepEqual(JSON.parse(JSON.stringify(c.sample(1000, true))), {
    a: { x: 5 },
    b: { opacity: 1 },
  });
  assert.deepEqual(JSON.parse(JSON.stringify(c.changes(0))), {
    a: { x: -5 },
    b: { opacity: 0 },
  });
  assert.deepEqual(JSON.parse(JSON.stringify(c.changes(0))), {});
  assert.deepEqual(JSON.parse(JSON.stringify(c.changes(25))), {
    a: { x: -2.5 },
    b: { opacity: 0.25 },
  });
  assert.throws(() => c.sample(NaN), /elapsedMs must be finite/);
}
{
  const { api } = fixture();
  const bad = [
    spec([], {}),
    spec([{ target: "bad!", property: "x", from: 0, to: 1 }]),
    spec([
      { target: "a", property: "x", from: 0, to: 1 },
      { target: "a", property: "x", from: 2, to: 3 },
    ]),
    spec([{ target: "a", property: "opacity", from: 0, to: 2 }]),
    spec([{ target: "a", property: "scale", from: 0, to: 1 }]),
    spec([{ target: "a", property: "x", from: Infinity, to: 1 }]),
    spec([{ target: "a", property: "x", from: 0, to: 1 }], { surprise: true }),
  ];
  for (const s of bad) assert.throws(() => api.compile(s));
  assert.throws(() =>
    api.compile(
      spec([{ target: "a", property: "x", from: 0, to: 1 }], {
        durationMs: 60001,
      }),
    ),
  );
}
{
  const { api, pending, step } = fixture();
  const box = { style: {} };
  let writes = 0;
  for (const prop of ["transform", "opacity"])
    Object.defineProperty(box.style, prop, {
      set(v) {
        writes++;
        this["_" + prop] = v;
      },
      get() {
        return this["_" + prop];
      },
    });
  const cancel = api.play(
    spec([
      { target: "box", property: "x", from: 0, to: 100 },
      { target: "box", property: "rotation", from: 0, to: 90 },
      { target: "box", property: "opacity", from: 0.2, to: 1 },
    ]),
    { box },
  );
  assert.equal(pending.size, 1);
  step(1000);
  assert.equal(
    box.style.transform,
    "translate(0px, 0px) rotate(0deg) scale(1)",
  );
  step(1050);
  assert.equal(
    box.style.transform,
    "translate(50px, 0px) rotate(45deg) scale(1)",
  );
  assert.equal(box.style.opacity, "0.6000000000000001");
  step(1100);
  assert.equal(
    box.style.transform,
    "translate(100px, 0px) rotate(90deg) scale(1)",
  );
  assert.equal(pending.size, 0);
  cancel();
  assert.equal(writes, 6);
}
{
  const f = fixture();
  const box = { style: {} };
  f.api.play(spec(), { box });
  f.step(10);
  f.media.set(true);
  assert.equal(
    box.style.transform,
    "translate(100px, 0px) rotate(0deg) scale(1)",
  );
  assert.equal(f.pending.size, 0);
  assert.equal(f.media ? 0 : 1, 0);
}
{
  const f = fixture(true);
  const box = { style: {} };
  f.api.play(spec(), { box });
  assert.equal(
    box.style.transform,
    "translate(100px, 0px) rotate(0deg) scale(1)",
  );
  assert.equal(f.pending.size, 0);
}
{
  const f = fixture(),
    box = { style: { transform: "none" } };
  const src = spec([
    { target: "constructor", property: "opacity", from: 0, to: 1 },
  ]);
  const cancel = f.api.play(src, { constructor: box });
  const stale = [...f.pending.values()][0];
  cancel();
  stale(10);
  assert.equal(f.pending.size, 0);
  assert.equal(box.style.transform, "none");
  const c = f.api.compile(src);
  src.tracks[0].to = -42;
  assert.equal(c.sample(100).constructor.opacity, 1);
}
console.log("temporal checks passed");
