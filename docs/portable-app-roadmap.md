<!-- SPDX-License-Identifier: MIT -->

# Portable application SDK delivery plan

The first milestone is one Dashboard source tree and one author-controlled
manifest exercised on OzmaOS Core and Windows. Native packages may differ.
This plan proposes work under [SDK governance](../GOVERNANCE.md). The
[profile](../spec/prose/profiles/portable-app-runtime.md) and
[schema](../spec/schemas/runtime/portable-app-v1.schema.json) remain authoritative.
Items below describe planned work and confer no provider qualification.

## 1. Close the manifest gap

For a new integration, record the application source, actual manifest, host and
validator revisions separately. The Core Dashboard terminal and package fixtures
exercise different boundaries. The host's `scripts/dashboard_portable_manifest.py`
selects its validator. Keep that pin for its reproduction. The pair below is
historical context for schema work, not a request to repin a runtime.

Follow the [application composition and rollout checks](contract-coherence.md#application-composition-and-rollout).
The later OzmaOS `4d679ef` Dashboard manifest validates against SDK `f0126b9`;
the earlier mismatch below is historical. Shape validation alone does not
establish an `org.ozma.fs.read` operation binding or its host enforcement.

At SDK `0dfbc50` the runtime suite passed six tests. The same validator
rejected the Dashboard manifest from OzmaOS `c55b0af`. Reproduce from the SDK
checkout with an adjacent OS checkout for manual diagnosis only.

```sh
python3 -m unittest discover -s conformance/suites/runtime -v
python3 tools/validate-portable-app.py examples/runtime/dashboard-portable-app-v1.json
python3 tools/validate-portable-app.py ../ozmaos/apps/core-dashboard-cli/app-manifest.json
```

Keep dependencies one-way. Publish portable fixtures here. OzmaOS CI consumes
a pinned SDK and runs its own application through those fixtures. Never import
runtime code, fetch an OS checkout in SDK CI or copy a runtime implementation
into an MIT package without a provenance and licensing review.

| Public contract | Migration decision to test |
|---|---|
| `schema` and `sdk_contract` | Keep schema identity and negotiation separate from the OS `manifest_version`. Reject incompatible revisions before activation. |
| `capabilities[]` with requirement markers | Normalize required and optional arrays without losing intent. Reject duplicate IDs and ambiguous mappings. |
| Logging | Resolve the example's `org.ozma.app.logging.write` versus the OS `org.ozma.log.append` explicitly. Never infer read access. Preserve record, rate and aggregate byte limits across translation. |
| Settings | Preserve namespace binding, per-value and total quotas. A missing host guarantee must be visible to the caller. |
| `package_digest` | Specify exactly which bytes are hashed and signed. Test substitution of a native artifact, manifest or target. |

Resolve package identity before promising identical manifests. Evaluate a
common package index covering target-specific artifact digests, with a
versioned deployment envelope for signatures and platform IDs. Define the
hash input without self-reference. If the existing digest semantics cannot
support this layout, propose a versioned change and publish migration vectors.
Never silently reinterpret a digest or treat a manifest as authority.

## 2. Publish one behavioral suite

Extend [golden vectors](../conformance/golden/portable-app-runtime-v1.json)
with separately versioned operation sequences. Each case declares initial
state, host capabilities, inputs, expected responses, permitted effects and
final state. Keep raw parser cases as bytes to preserve duplicate keys.

- Exercise malformed input, unsupported versions, denied required capabilities,
  unavailable optional capabilities and context mismatch before side effects.
- Commit, reopen, lose a reply, look up the original request, replay identical
  content, conflict on changed content and deny cross-instance receipt access.
- Check log byte, rate and total quotas, drop accounting and typed errors.
- Compare normalized requests and outcomes across bindings. Test conversion
  in both directions and reject any loss of required semantics.
- Run the same suite on two independent providers. Record provider version,
  host build, backend, crash model, fixture digest and unsupported cases.
  Keep schema, simulated, native-host and guest results separate.

Publish a machine-readable compatibility matrix derived from locks containing
the full source commit and hashes of each profile, schema and vector set.
Track distribution tag, language package, application contract, service
revision, native ABI, transport revision and provider independently. Show
semantic and fixture differences on each update. Include both the older FS0
baseline and the selected OzmaFS revision in migration coverage for exact
JSON numbers, pinned/following opens and stream gaps.

## 3. Build portable clients in dependency order

| Order | Deliverable | First acceptance exercise |
|---|---|---|
| 1 | Rust types, client and test kit under `rust/` | Build the Dashboard client against a simulated provider and replay shared cases. |
| 2 | Public C interface under `c/` | Compile pinned headers and test negotiation with supported ABI revisions in downstream CI. |
| 3 | C++ wrappers under `cpp/` | Exercise ownership, error conversion and cancellation against the C interface. |
| 4 | Extend TypeScript | Run Dashboard authoring and inspection examples with matching capability results. |
| 5 | Extend Python | Automate validation, deployment planning and conformance reporting. |
| 6 | Kotlin | Exercise the same envelope and typed errors on JVM and Android. |

Keep generators, validators, examples and shared fixtures in the SDK.
Generate repetitive declarations from reviewed contracts, check regeneration
in CI and retain hand-written tests for behavior. Native services, enforcement,
signed installation and privileged ABI implementations stay downstream.

## 4. Shorten the application development cycle

Proposed CLI sequence, pending implementation and command-name review:

```sh
ozma new dashboard --language rust
ozma validate
ozma run --provider local
ozma test --conformance
ozma package --target windows-x86_64
ozma inspect capabilities
ozma deploy --target local-core
```

Deliver validation, scaffolding and a deterministic simulation first. Allow
scripted grants, denials, quota exhaustion, delays, lost responses, restarts,
resource exhaustion and simulated mesh disconnection without booting Core.
Expose requested, granted and unavailable capabilities in the inspector.
Label every simulated result. Package and deploy through authorized host
interfaces only after the package identity decision and native tests.

Later, evaluate shared scoped event and snapshot APIs, offline resumption
and a two-machine example with separate presentation, compute and storage.
Require explicit cursor gaps, revocation and disconnected behavior in the
fixtures before advertising these as portable features.
