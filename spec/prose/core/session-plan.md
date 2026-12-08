# C1 session plan, admission and effective feedback (draft 1)

This profile carries a reviewed KVMA candidate into target-local admission
and correlates the outcome with evidence of its effects. It uses the existing
experimental C1 JSON records. It does not introduce a protocol negotiation,
change ordinary `SessionSpec` or session lifecycle, or make the plan a grant.
It complements [Control](control.md), the [signal routing profile](../profiles/routing.md)
and the [live application identity companion](../profiles/application-identity.md).

## Records and identity

The [JSON Schema](../../schemas/core/session-plan-draft-1.schema.json) root
validates `Plan`. Use its `#/$defs/admission` fragment for the existing
`SetupAdmission` object and `#/$defs/feedback` for `Feedback`. Other fragments
define `resource`, `connector`, `directional_port`, `interaction`, `evidence`,
`model_observation`, `capability_observation`, and `residual`. There is no
additional envelope on the wire. SDK identifiers are lookup keys; the plan's
`version` remains `ozma-core-plan-experimental-1`. Unknown C1 record fields
are rejected. The nested Aperture receipt is owned by Aperture: the SDK
checks its outer shape and retains the nested values as supplied.

IDs are opaque, case-sensitive strings. A resource is `(scope, resource_id)`;
names, addresses and model matches are metadata. A connector groups one or
more directional ports under the full resource and a local `connector_id`.
The directional `port_id` is the existing port ID local to its graph device.
Source and sink are relative to the routing graph. A media source need not
be the source of the Setup request. A `route_id` identifies a route in its
observed scope; a route can exist without corresponding graph port evidence.
The interaction endpoint pairs its own resource with a local `endpoint_id`.
No such reference conveys authority.

`Evidence` records publisher `source`, `scope`, coverage `status`,
`observed_at`, `max_age_seconds`, and an optional `revision` (absence and
`null` are equivalent). The reference accepts RFC 3339 timestamps with
offsets and up to nine fractional digits, on the ordinary UTC timeline
(leap-second encodings are outside these vectors); serialize in UTC. Age is
in seconds: complete evidence at the required scope is usable for
`0 <= now - observed_at <= max_age_seconds`. Partial, unavailable, future and
stale evidence do not qualify. A plan's observation requires a non-blank
opaque revision that changes when relevant producer bindings change. This
shares the runtime N1 scope and evidence vocabulary. Network observations
may be related to a C1 connector through an explicitly observed attachment;
matching IDs, interfaces or addresses do not imply that relation or equate
network ingress/egress with graph source/sink.

## Approval and admission

1. Display the request's plan, required capabilities, authority ceiling,
   scope, ordered alternatives and validity `[valid_from, expires_at)`. A
   plan has unique requirement IDs and alternative IDs. It includes `view`;
   alternatives are within its scope and have an interaction endpoint if
   and only if the permission set includes `control`.
2. Retain the exact immutable approved plan and approved candidate for the
   authenticated requester. Use that retained plan for admission. An
   admission object carries `plan`, `alternative_id` and optionally
   `expected_input_owner`, the current session ID when reserving a control
   replacement for local handoff. The reservation is not a focus transfer.
   A listed fallback is not implicit approval. If another alternative is
   explicitly approved, recheck its actual target, route, interaction,
   permissions and supporting observations against the same requirements.
3. At admission compare the current request ID, resolved target, route and
   interaction with the plan. Check both observations for freshness and
   scope, and require the same source and revision. For each requirement
   require exactly one capability finding for its target and capability,
   with fresh scoped evidence and a bound executable provider. A unique
   model match is useful discovery metadata; it does not substitute for an
   executable capability finding. Do not publish an executable finding for
   a catalog claim or an unbound provider.
4. `required_grants` is the existing `PermissionSet`: an array of permission
   names read as a set. Derive the requested permissions from the actual
   `SessionSpec` using the session protocol's rules; they must equal the
   plan's set. The proposed target-local grant must also equal that set: a
   missing permission leaves a hard requirement unmet, and an excess would
   exceed the approved ceiling. Use the same checked grant when applying
   existing target policy, consent, capacity and ownership checks. They
   may still deny or pause the session.

Each residual reports `requirement`, limiting `reason`, and possible
`recourse`. Invalid structures and ambiguous IDs fail before admission;
failed revalidation or unmet requirements return residuals. The reference
checks take approval, provenance, and current facts from trusted owners out
of band. They do not sign plans, authenticate evidence, enforce local policy,
or reserve resources.

## Effective feedback

Correlate `request_id`, `plan_id`, `alternative_id` and `session_id` with the
actual admission and preserve `session_state` and the target's Aperture
`policy_receipt`, if supplied. Report at most one outcome for each planned
requirement. `acknowledged` records acceptance of an operation; `verified`
requires an effect observation on that admitted session and alternative,
from a trusted observer, at or after `admitted_at` and still fresh in the
target scope. Missing outcomes, acknowledgement, and stale or pre-admission
observations leave verification residuals. A `verified` tag alone does not
authenticate an observer. `ready`, `streaming`, input ownership, policy
receipts and a sent frame do not prove decoded picture or target-observed
input. Keep those facts separate from the reported effects. Plan expiry
limits admission; later feedback is checked against the actual admission
and the effect observation's lifetime.

## Runtime mappings and evidence

Reference sources are pinned to Ozma runtime
[`3969e988a`](https://github.com/ozmalabs/ozma/tree/3969e988afc4b21a97ff15249486edd9006317f7).

| Consumer | Existing entry point and mapping |
|---|---|
| Controller Setup | `controller/setup_sessions.py::SetupPlan.from_binding` builds the reviewed `Plan` and the existing `SessionSpec` from the node observation. `controller/api.py` exposes `POST /api/v1/nodes/{node_id}/setup-plans` and `POST /api/v1/nodes/{node_id}/setup-plans/{plan_id}/accept`. It retains the plan by requester and target; accept takes only `alternative_id`. It forwards `{"spec":…, "admission":…}` to the node. |
| Node Setup | `GET /api/v1/sessions/setup` exposes the direct route observation; `POST` uses the existing `SetupAdmission`. `ozma-node/src/backend.rs::{observe_setup,check_setup,create_setup_session}` re-observes the binding, derives permissions and calls `ozma-session/src/experimental_plan.rs::Plan::check_candidate`. `controller-native` has exactly the `direct-native` alternative, `picture` and optional `input` (keyboard and absolute pointer), and a short-lived node-local capture/listener revision. `request_id` equals `plan_id` in this adapter. Do not substitute a routing graph explanation for the native binding or treat fixture fallback as an implemented Setup feature. |
| Node feedback and observers | `setup.feedback` inside the existing session response is the C1 feedback object. `setup.residuals` and input ownership/handoff status are separate. This runtime's `setup_feedback` emits no effect outcomes. A trusted decoder/render probe or target workload can supply effects separately if correlated to the accepted session. A sink acknowledgement alone does not prove changed target state. |
| Graph and provider consumers | `controller/routing/core_plan_refs.py::directional_port_ref` requires an observed `PortRef` and explicit connector and scope. C5a supplies per-target, per-capability findings independently of model applicability. C3 projects live windows/bindings separately from interaction authority. |

See the [original C1 contract and runtime fixture](https://github.com/ozmalabs/ozma/blob/3969e988afc4b21a97ff15249486edd9006317f7/docs/core-plan-contract-c1.md)
for the C0 loopback mapping and its unproven graph/presentation joins.
The follow-up [Ozma integration](https://github.com/ozmalabs/ozma/pull/161)
adds input acknowledgement for successful submission to the authorized target
sink, with verification residuals for picture and target-application effects.
Run the [SDK vectors](../../../conformance/golden/session-plan-draft-1.json)
against the [offline reference checks](../../../tools/session_plan.py):

```sh
python3 -m unittest discover -s conformance/suites/core -p 'test_core_session_plan.py' -v
OZMA_RUNTIME_ROOT=/path/to/ozma python3 -m unittest discover -s conformance/suites/core -p 'test_core_session_plan.py' -v
```

The second run checks the runtime's Rust C1 fixture and actual Python Setup
producer with the SDK validator. Use an environment with the relevant Ozma
controller dependencies installed for runtime mapping checks. These vectors
qualify the draft mapping and its rejection rules. Live picture,
target-observed input, Setup fallback, provider/physical graph joins, and
permanent USB behavior require their own runtime evidence.
