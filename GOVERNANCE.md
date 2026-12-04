# Governance

## Scope

This repository owns the language-neutral Ozma contracts:

- protobuf protocol definitions and generated bindings;
- JSON Schemas and schema-id registry;
- IR specifications (device, widget, display, remote UI, application graph);
- the common graph and intent reference, optional profiles, and conformance
  gates that distinguish normative requirements from replaceable defaults;
- authoring/codegen/validation tools;
- reference client libraries and conformance vectors.

It does not own the Ozma runtime (controller, node, agent, mesh, grid). Those
stay in `ozmalabs/ozma` under AGPL-3.0 and consume this repository.

## Licensing rule

Everything here is MIT. Pull requests must be compatible with MIT. Code that
cannot be MIT (runtime services, business logic, OS integration) does not
belong here. CI checks license headers.

The dependency direction is one-way: **SDK must never import from the runtime
repository.**

## Versioning

- The SDK has its own semantic version (`VERSION`).
- Protobuf stays in package `ozma.v1`. Field numbers are part of the wire
  contract; removed numbers are reserved, never reused.
- `buf breaking` runs against the previous release tag for every change.
- Each schema id `org.ozma.<name>/N` has a status in `spec/registry.json`:
  `draft`, `stable`, `deprecated`. Stable ids only gain optional fields;
  breaking changes ship as a new `/N`.
- Generated bindings are versioned with the SDK and are never hand-edited.

## Release process

1. Merge contract changes with codegen output committed.
2. Run the conformance suite.
3. Tag `vX.Y.Z`.
4. Publish the tagged reference with its qualification notes. Publish language
   packages independently when they are ready and packaging credentials are
   available.
5. Bump the `sdk/` submodule in `ozmalabs/ozma` in a reviewed PR.

## Contributions

- One logical change per PR.
- Schema or proto changes include golden vectors and, where applicable, a
  migration note.
- New runtime features that need new contracts start here, not in the runtime
  repository.
