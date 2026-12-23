// Geometry transformation shared by vector surfaces and JavaScriptCore hosts.
globalThis.ozmaShapeEdit = (data, { type, ids }) => {
  if (
    !Array.isArray(data?.items) ||
    !Array.isArray(ids) ||
    ids.length < 2 ||
    ids.length > 256 ||
    ids.some((id) => typeof id !== "string" || !id || id.length > 128)
  )
    throw Error("Invalid layer selection");
  const set = new Set(ids),
    out = JSON.parse(JSON.stringify(data));
  const shapes = out.items.filter((it) => set.has(it.id));
  if (
    set.size !== ids.length ||
    shapes.length !== set.size ||
    new Set(shapes.map((it) => it.id)).size !== set.size ||
    shapes.some(
      (it) =>
        it.visible === false ||
        ![it.x, it.y, it.w, it.h].every(Number.isFinite) ||
        it.w <= 0 ||
        it.h <= 0,
    )
  )
    throw Error("Stale layer selection");
  const minX = Math.min(...shapes.map((it) => it.x)),
    minY = Math.min(...shapes.map((it) => it.y));
  const right = Math.max(...shapes.map((it) => it.x + it.w)),
    bottom = Math.max(...shapes.map((it) => it.y + it.h));
  if (type === "distribute-horizontal") {
    if (shapes.length < 3) throw Error("Select three layers");
    shapes.sort((a, b) => a.x - b.x);
    const step = (shapes.at(-1).x - minX) / (shapes.length - 1);
    for (let i = 1; i < shapes.length - 1; i++) shapes[i].x = minX + i * step;
  } else
    for (const it of shapes) {
      switch (type) {
        case "align-shapes":
          it.x = minX;
          break;
        case "align-top":
          it.y = minY;
          break;
        case "align-right-edges":
          it.x = right - it.w;
          break;
        case "align-bottom":
          it.y = bottom - it.h;
          break;
        default:
          throw Error("Unknown transformation");
      }
    }
  return out;
};
