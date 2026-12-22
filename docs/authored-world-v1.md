# Authored world v1 (draft)

`org.ozma.authored-world/1` is a closed envelope with exactly `schema`, `revision`,
`required`, `landmarks`, `materials` and `scenes`. Revision is exactly `1`; the
required list is exactly `landmarks/v1`, `materials/v1`, `scenes/v1` in that
order. Landmarks and scene cuts have unique, nonempty names (maximum 80 chars).
Limits are 64 landmarks, 16 materials and 12 scenes.

Landmarks match `ozmastudio/graph/src/workspace.ts`: `{name,region,id,binding,x,y,z}`;
coordinates are finite in `[-1,1]`, region is at most 80 characters, and id and
binding are nonempty strings of at most 4096 characters. Materials represent
workspace behaviors from `behaviors.ts`: `{metric,threshold,color,scale}`, with
metric `running`, `queued` or `attempts`, integer threshold `[1,1000000]`, six-digit
hex color, and finite scale `[0.5,2]`. Scenes match `SceneCut`: `{name,view,layout,
comparison,depth}`. Layout is one of `orbit`, `layers`, `matrix`, `spatial` or
`dependencies`; comparison is the same enum or null; depth is boolean. `view` is
validated using the closed `org.ozma.world-view/1` contract, represented locally
under the schema's `$defs`. Unknown fields are rejected throughout. Semantic
validation requires callers to independently supply support for all three
entries in `required`; missing any one rejects the envelope.

The schema, Python and TypeScript semantic validators use the shared vectors in
`conformance/golden/authored-world-v1-*.json`. This is a draft contract, not a
claim that a Studio consumer admits or renders this envelope. Run:

```sh
PYTHONPATH=python python -m unittest conformance.suites.python.test_authored_world -v
npm --prefix typescript test
```
