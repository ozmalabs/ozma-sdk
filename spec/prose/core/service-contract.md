# Service contracts — draft 1

For the assurances, budget and authority governing a particular fulfillment,
see [relational fulfillment and assurance contracts](fabric-assurance.md).

A contract describes the observable obligations of participants. A declaration
is reusable across meshes, provider resources and transports. An authorized
description of a registered service MUST supply the declaration or a resolvable
reference to its exact revision in the declaring context. A nested service has
its own declaration. Resolving it does not confer authority to invoke it.

## Canonical contract IR

The definition registered by a compliant service is a [contract IR](../../schemas/core/contract-ir-v1.schema.json)
or a reference to a pinned IR. Native JSON below is its authoring syntax.
The IR records the language revision and a root term. Terms have a constructor
and ordered operands (terms or strings). A dialect defines each constructor,
arity, binding scope and interpretation. Identifiers, references, cycles via
references, declaration order and dialect-specific rules must survive lowering.
Unknown constructors can be forwarded intact; do not interpret them as no-ops.
A self-contained multi-document import must include dependencies as terms with
their resolution contexts; a referenced but absent import is an open contract.

A lossless codec must recover its input from the IR alone and preserve the
original language's interpretation. Source-byte equality tests the first law;
provider/client traces or language-specific validators test the second. There
is no promise that a translation into a *different* language exists. Reject
an unsupported export rather than dropping an obligation.

The reference [JSON codec](../../../tools/contract_ir.py) uses `json:document`,
ordered objects, arrays and member terms, with exact lexical leaves. Native
operation members are `ozma:operation`; their fields use `ozma:<field>`.
OpenAPI 3.1 HTTP operations in `paths` use `openapi:operation`. All other JSON
members remain structured, including extensions. Import uses UTF-8 JSON
without BOM; export preserves its bytes. For example:

```
python3 tools/contract_ir.py import-json conformance/golden/cleaning-status-contract.json /tmp/status.ir
python3 tools/contract_ir.py export-json /tmp/status.ir /tmp/status.json
```

This codec covers single JSON documents. Other source syntaxes and semantic
interpreters need dialect codecs; the generic term schema alone does not
qualify one. An artifact URI alone is not a lossless translation.

## Native contract model

### Negotiated wire representation

The core [peer-selected language rule](reference.md#peer-selected-languages)
applies to all contracts and protocols, including custom interaction protocols
and domain-specific IRs. Compact service dispatch below is one application.

The contract graph is the reference for meaning. Peers MAY exchange ordinary
operation traffic using Protobuf, a dynamically agreed packed layout, or any
other encoding that preserves the selected contract. Neither discovery nor
invocation requires transmitting the graph on every call.

Before using a representation, both peers MUST agree on the scoped contract
and revision, the operations or stream it covers, and the codec and exact
mapping (for example, the Protobuf message descriptors or packed field layout).
An existing session negotiation or pre-agreed binding can supply this agreement.
A codec name alone does not identify a layout. Switch at an agreed message or
stream boundary so in-flight messages remain decodable under their original
mapping. Without agreement, retain an already agreed representation if one
exists; otherwise report that no compatible binding is available.

This agreement covers addressing and dispatch as well as payloads. Once the
caller opens a scoped service, its binding MAY encode the service, subservice,
operation, field names and enumerated outcomes as compact tags, or omit a
selector already fixed by the stream. For example, a binding might encode
`vacuum → cleaning-status` as service `7` and `coverage` as operation `2`.
Subsequent requests need carry neither name. The caller invokes the same
contract operation without allocating, passing or interpreting either tag.

Tags MUST be unambiguous within the agreed mapping and its lifetime. An
unknown or expired tag MUST NOT dispatch. When replacing a mapping, peers
MUST keep old traffic distinguishable or drain it before reusing a tag for
another target. Compact dispatch preserves the resolved target and its
authorization checks.

The decoded interaction MUST preserve every distinction the contract makes.
For example, a compact encoding of `coverage` must distinguish a successful
`unknown` result from an `unknown-pass` failure. Changing that encoding does
not change the contract revision or authorize a different operation.

### Contract-only consumption (normative)

Given a registered service, its contract and a client implementing the
declared dialect and binding, an authorized caller MUST be able to use the
entire advertised interface without provider-specific documentation, source
code, examples obtained elsewhere, or guesses based on names. This applies
to imported contracts claiming Ozma compliance as well as native contracts.
A faithful import of an underspecified interface remains underspecified.

For each operation, document its purpose, how to invoke it on the selected
service, and how to interpret its result in the structured `description`
fields where useful. Only `purpose` is mandatory; descriptions are explanatory.
Encode decidable rules in structured fields whenever the vocabulary permits.
`effects: []` declares no observable side effects; omission makes no claim.
`repeatSafe: true` permits repetition but does not promise identical observations.
`inputFrom` identifies the scoped producing contract and exact revision, its
operation, and a literal top-level field of its successful result. Use that
field as the entire input, after validating it against the input schema. Do not
take values from a failure, a different instance or revision, or another mesh.
For `decision`, supply observed booleans from one snapshot. Evaluate cases in
order: skip a guard if any known fact contradicts it. If it could match but
needs missing facts, report those names; never assume they are false. The
first fully matched guard selects its typed return or failure; otherwise
select the mandatory fallback. Static validation checks every possible branch
against the declared payload schema. Use `recovery` for caller guidance
when applicable. Keep payload types and declared failures in their existing
schema fields. In particular, explain how to invoke the operation on the selected
service, where required input values come from, and how to interpret success
and each declared failure. Include applicable units, defaults, authority,
ordering, effects, timing, cancellation, and recovery rules. For streams,
include establishment, event meaning and termination. Required dependencies
and child contracts must be available through the contract or its pinned
references. Live values such as an endpoint binding, a grant or a pass ID
need not be embedded; the contract must explain how a caller obtains or
supplies them. Credential values do not belong in documentation.

The conformance question is practical: give a consumer the contract and its
declared dependencies alone. Can they construct a valid invocation, interpret
each distinguishable outcome, and choose a permitted next action? If the
answer depends on asking the provider, the contract is incomplete even if
its descriptor validates and round-trips perfectly.

The [descriptor](../../schemas/core/service-contract-v1.schema.json) identifies
a contract and immutable revision. Registering a different declaration under
the same scoped identity and revision is a conflict. Operation keys are local
to the declaration. Each operation names its interaction pattern, input and
output, allowed service failures, caller assumptions and provider guarantees.
For native read/write/call these are request and successful reply types; for
subscribe they are subscription request and individual event type. Use
`{"type":"null"}` for the JSON value null and `false` for an impossible payload.
Each payload is an inline JSON Schema 2020-12; `true` means unconstrained.
`external` leaves the interaction to a required versioned profile. There is
no implied HTTP method, IP address, exactly-once delivery, retry permission,
or global identifier. A lost reply leaves an effect uncertain. An empty
failures map declares no service-level failures, not infallible transport.

Each assumption and guarantee is normative for the operation. State units,
timing origin, scope and observation conditions when material. Guarantees must
hold for every admitted interaction under its assumptions. Requirements about
permitted histories (e.g. cancel only before commit) apply across calls.
If a client relies on machine interpretation of such a rule, supply a required
profile defining its interpretation. Prose alone cannot establish automated
compatibility. For a composed service, establish that upstream guarantees meet
downstream assumptions under the actual wiring, including failure and timing.
Some assumptions may remain obligations of the environment.

### Profiles, bindings and compatibility

A profile identifies its language/version and artifact reference. Resolve the
reference relative to the pinned declaration in its publishing context; retain
the original artifact and its dependencies at fixed revisions. A required
profile is conjunctive with the native declaration. On conflict the declaration
is invalid. On an unavailable or unsupported required profile report unsupported
and do not dispatch. Informative profiles cannot change acceptance or effects.
Opaque preservation is sufficient for forwarding; it is insufficient to claim
semantic translation. An adapter must disclose omitted or weakened semantics.

A replacement is substitutable for an existing client if it accepts that
client's previously valid inputs and histories without stronger assumptions,
and its possible outputs, failures, effects and histories still satisfy the
old guarantees. This includes progress obligations. Identical JSON shapes or
a larger version number do not establish refinement. Absent a justified
compatibility claim, select an exact supported revision or report unsupported.

### Why these boundaries exist (informative)

| Source | What a faithful Ozma description must preserve |
|---|---|
| [Benveniste et al., Contracts for Systems Design](https://team.inria.fr/hycomes/research-topics/contracts-for-system-design/) | Assumptions, guarantees, composition and refinement; compatibility depends on the environment. |
| [Liskov and Wing, behavioral subtyping](https://doi.org/10.1145/197320.197383) | Invariants and observable history as well as input and result types. |
| [Session types](https://doi.org/10.1145/2827695) | Roles, message order, choices and termination. A list of valid messages cannot describe a legal conversation. |
| [WoT TD 1.1](https://www.w3.org/TR/wot-thing-description11/) | Properties, actions, events, forms and security requirements; multiple forms can implement one affordance. |
| [OpenAPI 3.1](https://spec.openapis.org/oas/v3.1.0.html), [AsyncAPI 3](https://www.asyncapi.com/docs/reference/specification/v3.0.0) | HTTP serialization and callbacks; asynchronous sender/receiver perspective, correlation, replies and protocol bindings. Preserve the source documents for those semantics. |
| [gRPC](https://grpc.io/docs/what-is-grpc/core-concepts/), [WIT](https://component-model.bytecodealliance.org/design/wit.html) | Duplex streams, cancellation and deadlines; typed resource handles, ownership and borrowing. A JSON array or string cannot stand in for their lifetimes. |
| [DDS 1.4](https://www.omg.org/spec/DDS/1.4), [WSDL 2.0](https://www.w3.org/TR/wsdl20/) | Requested/offered QoS, durability and deadlines; message exchange patterns, faults, abstract interfaces and concrete bindings. |

Ozma adds mesh-relative discovery, independently scoped subservices, grants,
and evidence of physical effect. For example, a vacuum may report that a pass
ended without knowing coverage. A bridge that turns that report into “complete”
violates the guarantee even if its output validates against the payload schema.
