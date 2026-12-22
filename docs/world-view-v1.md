# World view v1 (draft)

`org.ozma.world-view/1` is a closed, read-only envelope for camera and world
environment presentation state. It has exactly `schema`, `revision`, `required`,
`camera` and `environment`; both nested records are closed and require every
listed field. Revision is exactly `1`. The required capability array contains
exactly `camera/v1` and `environment/v1`, in either order. A consumer must
independently verify that it supports **both** before applying the record. This
contract does not authorize operations, fetch data, or cause external effects.

Camera bounds follow the current Studio `workspace.ts` parser: zoom `[1,100]`,
pan offsets `[-100,100]`, yaw `[-2π,2π]`, and pitch `[-1.56,1.56]`. Environment
matches `world.ts`: a six-digit `#RRGGBB` background, light `[0.2,2]`, and haze
`[0,1]`. Values must be finite; booleans are not numbers. The schema is draft
and does not assert that any host consumes or renders this contract.

The Python and TypeScript validators exercise the same positive and negative
vectors under `conformance/golden/world-view-v1-*.json`. Run:

```sh
PYTHONPATH=python python -m unittest conformance.suites.python.test_world_view -v
npm --prefix typescript test
```
