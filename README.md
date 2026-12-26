# Ozma SDK

> Easy things automatic. Hard things easy. Amazing things possible.

Ozma lets an application describe an outcome, a service advertise what it can
do, and a host choose how to present the interaction. The SDK gives them a
shared vocabulary: versioned contracts, schemas, language bindings and tests
you can run without a controller.

Consider **“Show this camera here.”** A camera can offer a video stream without
knowing whether *here* is a desktop window, a wall display or a screen inside a
virtual workshop. Each host can describe what it accepts. The [Fabric](spec/prose/core/fabric-assurance.md)
design lets peers find a permitted way to connect them. Adding a display should
require describing that display once, instead of writing an integration for
every camera.

**Start here:** [Run an example](#run-one-task-through-two-interfaces) ·
[Agent instructions for building applications](AGENTS.md) ·
[Build something](#choose-a-starting-point) · [Explore the contracts](#trace-a-contract-change) ·
[Check implementation status](spec/README.md)

## Choose the right source

The website widget exercise uses a tagged SDK. Follow that tag for the exercise.
For a runtime change use the consumer’s recorded SDK revision. For this branch,
record `git rev-parse HEAD` alongside `VERSION`; two revisions can share a version.
The [portable app plan](docs/portable-app-roadmap.md) distinguishes manifest
validation from working operations on a host. Start with the controller-free
example below before trying a provider.

| Question | Where to look |
|---|---|
| What survives a save or a host change? | [Writer, Sheets, Slides and Canvas](docs/suite-layouts.md) and [open limitations](docs/application-intent-bugs.md). A layout name alone does not establish native control coverage. |
| Can a host implement the data operation? | [OzmaDS delivery plan](docs/ozmads-roadmap.md). Check the provider and operation independently. |
| What does the graph show? | [Graph workload](docs/graph-workload-v1.md) and [experimental span observation](spec/prose/core/span.md). A validated observation has no execution effect. |
| Can I distribute an app? | [OzmaPack](spec/prose/ozmapack.md). Check the actual host’s admission, update and recovery evidence. |

## Run one task through two interfaces

With Rust and Cargo installed, run this from the repository root:

```sh
cargo test --locked --manifest-path rust/ozma-interaction/Cargo.toml --test hosts
```

The [host tests](rust/ozma-interaction/tests/hosts.rs) use a command-line parser
and an in-memory terminal UI. Both resolve to the same application task. No
physical device changes focus. Cargo may download dependencies on the first run.

Open the [controller fixture](conformance/golden/application-interaction.json)
and look for `focus.activate` in `application.tasks`:

```json
{
  "contract": "nodes",
  "revision": "1",
  "operation": "activate",
  "permissions": ["focus.activate"],
  "confirmation": true,
  "updates": "focus"
}
```

The distinction that matters is **selecting a node versus activating it**.
Moving through the list changes `selected`, a local state slot. Activation
requires an explicit invocation, confirmation and permission. The service owns
`focus`. Restoring a selection after a restart must never activate the node.

This is why [application semantics](spec/prose/profiles/application-interaction.md)
come before widgets. The application defines state ownership and tasks. The
interaction trace records edits, invocations, results and failures. Presentation
hints help each host choose controls. A widget, CLI command or browser tool can
expose a task without granting permission to perform it.

The goal is one Rust core across native applications, WebAssembly, terminal UIs
and the CLI. The example above exercises the CLI and terminal paths. See the
[portable application roadmap](docs/portable-app-roadmap.md) for the remaining
host work and [WebMCP](spec/prose/profiles/webmcp.md) for the browser bridge.

## Choose a starting point

| I want to… | Start with | What to check |
|---|---|---|
| Build a widget or application | [Temperature widgets and hall controls](examples/authoring/README.md) | Validate the manifest, window composition and binding references locally. |
| Define a service | [Service contracts](spec/prose/core/service-contract.md) · [Cleaning job](conformance/golden/cleaning-job-contract.json) · [Status query](conformance/golden/cleaning-status-contract.json) | Follow `passId` from the accepted job into the coverage query. Acceptance alone says nothing about coverage. |
| Connect an HTTP client | [Web-service profile and TypeScript example](spec/prose/profiles/web-service.md#consumer-and-evidence) | Use the reviewed binding for routes, effects and event streams. |
| Describe a device | [Characterization examples](examples/device-characterization/) · [Profile](spec/prose/profiles/device-characterization.md) | Separate measured behaviour from unverified device claims. |
| Provide data or local context | [Python client](python/README.md) · [Data services draft](spec/prose/profiles/ozmads.md) | Check the exact provider, operation and scope exercised by the fixture. |
| Exchange program graphs | [OzmaDS code graph](spec/prose/profiles/ozmads-code-graph.md) · [Python binding](python/ozma_sdk/ozmads_code_graph.py) | Draft representation and pinned source projection; no execution rights. |
| Manage changes across OzmaFS and OzmaDS | [OzmaDelta](spec/prose/profiles/ozma-delta.md) · [Python API](python/ozma_sdk/ozma_delta.py) | Preview and publish changes, and exchange retained history through [ChangeIR](spec/prose/profiles/change-ir.md). |
| Mount data through OzmaFS | [FUSE adapter](examples/ozmafs/README.md) · [Code and Git providers](examples/code-graph/README.md) | Compose pinned files from independent backends in a read-only Linux mount. |
| Edit one inventory through files, SQLite and Git | [Three-client pilot](examples/inventory/README.md) | Preview and publish independent edits atomically, export public ChangeIR history and mount any generation. |
| Register editable OzmaFS views | [Python session API](examples/ozmafs/sessions.md) · [Settings example](examples/ozmafs/settings.py) | Supply domain transformations and publication rules; share checkout, preview and generation checks. |
| Synchronize and tier files | [OzmaDelta synchronization](examples/ozmafs/sync.md) | Review copy, mirror, two-way and tiering plans; transfer locally or via rsync or rclone. |
| Serve and project one object bucket | [OzmaDS object service](examples/ozmafs/s3.md) | Write through S3 or the native API, compare visible revisions with OzmaDelta and mount pinned files, SQLite and Git. |
| Observe infrastructure changes | [Terraform apply and drift](examples/infrastructure/README.md) | Record the approved plan, real execution attempt, observed effects and subsequent divergence. |
| Trace an incident to a verified repair | [OzmaDelta operations](examples/infrastructure/README.md#external-observations-and-repair) | Link decisions to external observations, enforce deadlines and leases, and verify signed evidence. |
| Run a multi-provider change workflow | [OzmaDelta services](examples/infrastructure/services.md) | Watch Deployments, renew leases, replicate signed events and compensate a local OpenTofu/Ansible workflow. |
| Coordinate a Deployment scale-up | [Kubernetes and etcd](examples/infrastructure/providers.md) | Schedule checks, approve a replica floor repair, and check the changed Deployment separately from pod availability. |
| Adapt an active project | [Adaptive development](docs/ozmadelta-evolution.md) | Trace intent, replan, examine past determinations and collect isolated OMP sessions. |
| Coordinate governed delivery | [Delivery DAG and qualification](docs/ozmadelta-delivery-dag.md) | Select work, check capabilities, dispatch durable orders and verify outcomes. |
| Amend a change or plan a project | [Recursive changes and projects](examples/projects/README.md) | Review amendments under existing policy, compare baselines and verify requested outcomes. |
| Review a PR or rollup | [OzmaDelta meta-changes](spec/prose/profiles/ozma-delta.md#meta-changes-pull-requests-merge-requests-and-rollups) | Pin nested requests and verify application per member. |
| Reconnect an offline editor | [Collaboration and delivery](examples/coauthor/offline.md) | Rebase tracked edits, project DOCX review markup and disclose selected change facts. |
| Coauthor a document | [OzmaDelta Track Changes](examples/coauthor/README.md) | See other participants and selections, propose text edits and review changes. |
| Compose SQL reports across snapshots | [Local analytical warehouse](examples/warehouse/README.md) | Join pinned sources, branch inputs, reuse report outputs and publish CSV, JSON and SQLite through OzmaDS. |
| Publish reviewed object changes | [Working copies and write contracts](examples/warehouse/README.md#review-and-publish-object-edits) | Reconcile Git, files and SQLite with live S3 and native writes. Apply optional provider-defined admission checks. |
| Implement a protocol peer | [Protobuf sources](spec/proto/ozma/v1/) · [Wire protocol](spec/prose/protocol/) | Preserve field numbers and presence semantics across revisions. |

## How an intent reaches a provider

[Admissibility](spec/prose/core/admissibility.md) lets a host or agent ask
which tasks can advance an intent now. The camera example derives available
steps from scoped facts and shows why a step is blocked. It runs offline.

1. **Describe the outcome.** An [intent](spec/prose/core/temporal-intent.md)
   names a target, constraints and when the result is useful. [Attention](spec/prose/core/attention.md)
   describes what needs a person's involvement.
2. **Find a permitted route.** The World Graph relates identities, capabilities,
   resources and transports. A matching capability is evidence that a route may
   work. Access still depends on [scope and grants](spec/prose/core/scoped-access.md).
3. **Reserve resources when needed.** A [host lease](spec/prose/core/resource-lease.md)
   bounds capacity and lifetime. A task claim and a host lease have separate
   owners. Neither substitutes for the other.
4. **Observe the result.** Record what happened, what failed and what remains
   unknown. A missing observation cannot establish success.

For a local video stream, a D-Bus adapter could negotiate access and pass a
DMA-BUF descriptor. The display could then read the producer's buffer directly.
The [Fabric draft](spec/prose/core/fabric-assurance.md#local-ipc-and-zero-copy-payloads)
prefers zero payload copies where safe and supports extensible IPC. A descriptor
handoff alone cannot prove zero-copy: a later conversion or GPU readback may
still copy the frame. Adapter support and copy counts need target-specific
evidence.

## Trace a contract change

The SDK has an offline graph of its own definitions and evidence. Use it to
find who owns a contract, which rules constrain it and what could be affected
by a change. It reads the checkout and needs only Python 3.11 or later.

```sh
python3 -B tools/sdk_graph.py
python3 -B tools/sdk_graph.py --explain org.ozma.resource-lease/1
python3 -B tools/sdk_graph.py --impact org.ozma.service-contract/1
python3 -B tools/sdk_graph.py --aperture verify --subject org.ozma.service-contract/1 --depth 2
```

The [graph guide](docs/sdk-graph.md) explains the output. The four
[apertures](docs/sdk-apertures.md) focus on orientation, implementation, review
and verification. A link to a test identifies where to look; a passing result
must come from running that test against the revision under review.

For a contract change, update the [registry](spec/registry.json), schema, prose
and [conformance fixtures](conformance/) together where applicable. Include a
case that should fail. Review [record and operation coverage](docs/results/meta-G02.md)
and [wire and ABI checks](docs/results/meta-G04.md) before changing a consumer.

## Packages, revisions and licensing

Use a reviewed SDK tag or commit. [VERSION](VERSION) identifies this checkout's
reference version. Language package versions and individual contract revisions
are tracked separately. The [specification index](spec/README.md) distinguishes
implemented interfaces, draft requirements and qualification evidence.

- [TypeScript](typescript/README.md): install `@ozma/sdk` from a pinned checkout.
  The package is unpublished. Generated protobuf bindings are committed;
  consumers do not need `buf`. Regenerate rather than editing `typescript/src/gen`.
- [Python](python/README.md): install from `python/` for contract tools and the
  read-only repository context client.
- [Rust](rust/ozma-interaction/): draft interaction types, examples and host tests.

The SDK is [MIT licensed](LICENSE). The [Ozma runtime](https://github.com/ozmalabs/ozma)
is AGPL-3.0 and consumes a reviewed SDK revision through its `sdk/` submodule.
Updating that pin is a separate release decision.

[Contract qualification](docs/contract-coherence.md) · [SDK delivery plan](docs/sdk-delivery-dag.md) ·
[Graph maintenance plan](docs/sdk-graph-plan.md) · [Application authoring](spec/prose/profiles/app-authoring.md)
