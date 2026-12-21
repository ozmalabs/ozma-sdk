# OzmaDraw

OzmaDraw is delivered as a separate application through the SDK delivery CLI. Bundle the example delivery and admit it with the `draw` capability:

```sh
PYTHONPATH=python python3 -m ozma_sdk.delivery bundle IMAGE examples/delivery/draw.json
PYTHONPATH=python python3 -m ozma_sdk.delivery admit HOST IMAGE --pin PIN --app draw --user alice --capability draw
```

OzmaDraw uses the separate launcher and shares the Office shell for Save, Open, and creating a new JSON document. Storage is limited to 1 MiB total per user and app. Click **Rectangle** or **Diamond** to add a shape. Choose **Connect**, then click two shapes to connect them. Shapes can be dragged; the inspector edits Label, Fill, Width, and Height. **Pen** draws ink, **Pan** moves the view, and **Fit** fits the drawing to the view. **Export SVG** exports an SVG.

The `.drawio` interchange is limited to plain-label, uncompressed, single-page files. Import/export excludes ink.

## Operational guide

### My drawings

The **My drawings** tab provides 12 workspace profiles: Whiteboard, Flowchart, Architecture, Network, Database, UML, Mind map, Workflow, Ocelot, Ozagia, OzmaQueue, and Ozma Studio. Use **Insert template** to replace the current drawing with a starting example; if the drawing is populated, confirmation is required. The inspector exposes **Semantic type**, **Resource URI**, **Revision**, and **Properties JSON**. These metadata fields are illustrative annotations, not authoritative resource records or proof of access, validity, or revision state.

Templates are starting points, not substitutes for specialist applications: they do not provide those applications' domain-specific validation, execution, or editing behavior. Layout changes in OzmaDraw are not synchronized to upstream resources or specialist apps.

### Shared boards

To admit users Alice and Bob with drawing access, grant both users and the `draw` capability:

```sh
PYTHONPATH=python python3 -m ozma_sdk.delivery admit HOST IMAGE --pin PIN --app draw --user alice --user bob --capability draw
```

Create a shared board, then use member grant and member revoke to manage its membership. Board lists poll every 1 second; edits use a 500 ms debounced autosave and version compare-and-swap (CAS). If a CAS conflict contains disjoint object changes, those changes can be merged. Otherwise retain or export the local copy, then reload the current board before continuing.

Board history shows prior revisions. Current members can see earlier revisions as well as the current board; revoking membership does not retroactively erase what a member has already seen or copied. Shared-board data is not encrypted. A save writes the SQLite snapshot, `OzmaDelta`, and `board.changed` event in one transaction.

### Resources

Live projections in **Resources** are read-only; personal OzmaDS documents are editable. **Catalog** grants are limited to 100 resources. **OzmaQueue** is limited to 50 of the user's own events within the recent 500-event outbox. Ozagia access requires a dedicated grant and a configured service. Use **Edit copy** to make a local editable copy; it does not write changes back to the resource. When Live polling is selected, projections refresh every 5 seconds.

JSON transfer supports importing and exporting JSON documents. **OzmaDS** personal-key publishing and loading uses conditional ETag writes. **Ocelot Graph/Seed** JSON handling is local-reference-only and limited to 500 total nodes plus edges; it does not invoke an Ocelot engine.

To validate a workflow, export its workflow JSON and import it through **Resources**, then choose **Validate workflow**. Validation is distinct from execution. Trusted Python code can use `ozma_sdk.draw_workflow.plan(doc)` and execute a planned workflow with `execute(path, run_id, doc, expected_digest=..., handlers=..., authorize=...)`. Supply explicit handlers keyed by node ID and an authorization callback `authorize(node_id, digest)`. Browser actions never execute workflows; execution requires this trusted Python path and its explicit handlers and authorization.
