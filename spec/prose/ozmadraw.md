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

Live projections in **Resources** are read-only; personal OzmaDS documents are editable. **Catalog** grants are limited to 100 resources. **OzmaQueue** is limited to 50 of the user's own events within the recent 500-event outbox. Ozagia access requires a dedicated grant and a configured service. Use **Edit copy** to make a local editable copy; it does not write changes back to the resource. When Live polling is selected, diagrams refresh every 5 seconds. This polling is separate from the **Refresh live** action in the **Live resources** panel: refresh is explicit and on demand, not part of the diagram polling loop. Live mutability is optional and remains disabled unless an operator configures both a trusted projection provider and a grant. The default behavior is read-only.

With live mutability enabled, an owner can use **Notes** to submit a draft proposal exchanging notes for a resource, scoped to the authenticated principal, drawing revision, and expected notes version. This is a narrow proposal operation, not general resource editing. Local annotations and **Simulate** remain local and do not write to resources. A projection grant is not permission to write directly through the Notes application; direct Notes app writes remain separately governed by that application's own authorization.

An operator grants the feature with the CLI projection-policy command, for example:

```sh
projection-policy ROOT --user alice --edit --control
```

The policy replaces the prior grant for that user; invoking it with no flags disables the grant. A grant is tied to the applicable deployment, user, and resource/pin context. Pin changes or grant changes invalidate the grant and any associated authorization state; reconfigure deliberately after such changes.

The server may be configured with `--projection-provider /absolute/path/to/ozma-projections`. This must be an operator-installed, trusted on-demand Rust binary, built from the repository with:

```sh
cargo build --locked --release --manifest-path rust/Cargo.toml -p ozma-projections
```

The server invokes the provider with JSON on stdin and a SQLite path as an argument. Treat both the executable and its database access as trusted operator-controlled inputs; this is not a browser-supplied command or a general-purpose plugin interface. The provider is invoked on demand, not by the five-second diagram poll.

The Live resources panel exposes at most 50 recent, ready `delivery.state` events belonging to the current user's own Notes. The owner may request pause or resume using a strict control epoch. Stale epochs are rejected; refresh the live item to obtain the current epoch before retrying. This does not grant access to other users' events or provide general queue administration.

Writes use version/generation checks and a receipt recorded transactionally with the change. A replay is accepted only while the caller remains authorized, and returns the recorded result rather than applying the operation again. The notes value is limited to 60,000 bytes and the wire request to 128 KiB. The ledger and outbox update roll back together on failure. If the configured destination queue policy cannot accept the operation, the service fails closed with HTTP 503; it does not silently fall back to a local or untracked write. Receipts are retained without garbage collection so replay protection is not weakened by expiry.

The Rust workspace includes `ozma-authority` for scoped grants, `ozma-delta` for linear append, and `ozma-queue` for transactional enqueue only.

JSON transfer supports importing and exporting JSON documents. **OzmaDS** personal-key publishing and loading uses conditional ETag writes. **Ocelot Graph/Seed** JSON handling is local-reference-only and limited to 500 total nodes plus edges; it does not invoke an Ocelot engine.

To validate a workflow, export its workflow JSON and import it through **Resources**, then choose **Validate workflow**. Validation is distinct from execution. Trusted Python code can use `ozma_sdk.draw_workflow.plan(doc)` and execute a planned workflow with `execute(path, run_id, doc, expected_digest=..., handlers=..., authorize=...)`. Supply explicit handlers keyed by node ID and an authorization callback `authorize(node_id, digest)`. Browser actions never execute workflows; execution requires this trusted Python path and its explicit handlers and authorization.
