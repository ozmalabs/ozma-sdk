# Draft core: Control

**Status: draft.** This is a graph-level contract for governance controls.
It defines no wire format, policy language or device-control command. It
specializes the [reference core](reference.md) and the
[security and data lifecycle model](security-and-data-lifecycle.md).

An intent expresses an outcome. A **control** is a versioned rule issued by
an authority that governs whether or how an operation may occur. It can
govern a resource, an intent, an effect, a data version, a classification
assertion, another control or itself. The thing that evaluates a control
need not be the thing that enforces it. Graph membership and a plan are not
grants.

## Records and scope

| Record | Minimum semantic content |
|---|---|
| **Control revision** | Scoped ID, immutable revision and issuer; governed resource or typed selector and operation; rule effect (grant, prohibit, constrain or impose a duty); applicability and validity; authority and evaluator references. An opaque native rule can be referenced with its evaluator. |
| **Classification assertion** | Subject and version, vocabulary and label, asserting authority, basis or evidence, revision and validity. Preserve the source vocabulary and mapping fidelity. The assertion affects enforcement only through an applicable control that trusts the issuer and basis. |
| **Decision** | Subject, operation, resolved targets and route or stage; effective policy revisions, decision-time cutoff and freshness bound; outcome, constraints, duties and limiting reason. Pending evidence or consent is distinct from executable admission. |
| **Enforcement receipt** | Which point enforced which decision for which effect or copy, status, time and source. Distinguish acceptance, observed effect and verified duty completion. Receipts and their discoverability have their own controls. |

Selectors are scoped. Resolve them against a declared graph revision or
re-evaluate before use as the rule requires. A grant on a named binding does
not silently cover a new incarnation. Keep classification, integrity and
assurance, audience, permitted uses, and lifecycle separate. “Confidential,”
“verified,” and “expires on close” express different facts. A digest
identifies bytes; it does not authorize discovery or hydration.

## Evaluation and enforcement

1. Identify the operation, participants, input versions and possible effects,
   including reads, disclosures and copies along the route. Resolve the
   applicable authorities and whether each governing rule applies. Delegate
   to native evaluators where needed and preserve native combining semantics.
2. Combine the resulting constraints through the authorization apertures.
   An explicit grant must exist where required. Denial by an applicable
   authority blocks the affected operation even if another authority allows
   it. Keep `not applicable`, `indeterminate`, `pending` and `denied`
   distinct. Silence or an absent label never confers permission.
3. Bind admission to the approved scope, destination, effects, revisions
   and validity. Enforce where the effect can actually be prevented: for
   example, the renderer on capture, transport on disclosure, and storage
   on writes and restore. Re-evaluate on scope changes and at the relevant
   validity or freshness bound. Under partition use only explicitly allowed
   bounded offline authority; do not assume instant revocation.
4. Separate prerequisites (qualify a redaction path) from duties during or
   after execution (perform redaction, cut access at expiry, verify disposal).
   An unresolved prerequisite or a duty the route cannot meet blocks that
   route. Record evidence at the appropriate point; a transport ack proves
   neither policy execution nor disposal. Limit diagnostics so a denial
   cannot disclose a hidden resource, label or group membership.

## Changing controls and preventing lockout

Govern policy amendment, delegation, revocation and recovery under the
currently effective controls. Approve an exact candidate against its base
revision; a candidate cannot authorize itself. Authorization dependencies
must reach independently established bootstrap trust, even if ordinary
graph references are cyclic. Commit edits atomically at the owning authority.
For operations that could jointly remove the last usable admin path,
including credential, storage, membership and policy edits, check the
relevant dependency revisions together or serialize the changes. Checking
only one policy object's revision does not prevent lockout through two
otherwise valid edits.

The model permits deliberate lockout. Interactive tooling should preview
the effective loss, verify a replacement path before retiring the old one,
and block ordinary edits when recoverability cannot be established. Where
current policy permits intentional lockout, use a distinct approval bound
to the exact change. Recovery authority over policy does not grant payload
access or restore expired grants.

## Controls on data paths

Apply controls to content, metadata, derived versions and relevant copy
classes, including graph projections, caches, indexes, logs, backups, replicas
and exports. Joins and derivatives must respect applicable restrictions from
all inputs unless a separately authorized release rule permits otherwise.
Reclassification is not proof that earlier copies were updated or retrieved.

### Disclosure apertures and grain

A grant can authorize a particular view, representation, event or derived
answer for **any data type**. Grain describes what can be learned or used
from that view. A data contract declares its own projections and dimensions:
field selection, semantic detail, numerical precision, spatial region,
sample rate, aggregation, time range, history, or other relevant bounds.
Audience, permitted operations, purpose where enforced, and lifetime apply
to each projection. Unknown or unqualified projections cannot satisfy a
restricted grant.

Grain is not one global order. One representation is narrower only where
the data contract establishes that relation; otherwise views are separately
authorized. For example:

| Data | One permitted view | A separate view the grant need not include |
|---|---|---|
| Video | Person detected at the door | Live frames, face identity or recording |
| Audio | Device noise level | Waveform, transcript or speaker identity |
| Calendar | Free/busy for today | Titles, participants or historical events |
| Logs | Count of errors per hour | Raw messages, identifiers or individual timestamps |
| Document | Approved fields from a redacted copy | Full text, earlier versions or hidden metadata |
| Location | `home / work / out`, or a trip ETA | Coordinates or route history; place status and ETA are also separate grants |

For “Share my ETA with Sam,” an authorized processor can use precise
location and a destination to compute an arrival estimate. Sam receives only
the permitted output, for example “about 15–20 minutes,” updated no more than
every five minutes until arrival, cancellation, or the share deadline. This
does not grant Sam the coordinates, route, destination address or history.
Reading the inputs, sending them to a routing provider, and disclosing the
answer are separately authorized operations. A different provider is eligible
only if it can satisfy those same constraints.

Check the view as a sequence as well as a single response: frequent updates,
precise timestamps, answer variations, and metadata can disclose more than
the allowed grain. Apply the relevant bounds across repeated disclosures
within the sharing scope. Missing or stale evidence is not `out`, and an
unavailable estimate is not a reason to disclose a more revealing fallback.

[IETF GEOPRIV](https://www.rfc-editor.org/rfc/rfc6280.html) and
[RFC 6772 §6](https://www.rfc-editor.org/rfc/rfc6772.html#section-6) are
location-specific precedents for shaping disclosure and expressing retention
and retransmission rules. For any derived view, distinguish what can be
enforced at release from what can only be requested of an independent
recipient. The profile must not imply guaranteed recall after disclosure.

### Event apertures

An event grant can select a single occurrence by scoped identity or a class
of occurrences by a typed selector. Event types are open and namespaced;
they may describe explicit acts or announcements, scheduled occurrences,
inferences, derivations or compositions, and other origins defined by a
profile. Event class, occurrence identity, and how the event was produced
are separate. Origins can overlap: a scheduled check can produce an inferred
result. A class grant does not imply access to all its instances regardless
of scope, or to their payloads, source evidence or history.

Apply the aperture separately to publishing, subscribing, replaying,
disclosing, and acting on events. An inferred or derived event carries
attributable provenance and any required coverage or confidence evidence;
it does not confer authority to act or to read its inputs. Even the fact
that an event occurred, and when, can be protected. For example, a grant may
allow one “arrived” notification for a trip, or notifications for a class
of trips, without granting location data or the evidence used to infer arrival.

### Retention and disposal

Distinguish the last permitted use, minimum retention (including holds),
required disposal or inaccessibility, and evidence of disposition. A duty
may accept [cryptographic erasure](security-and-data-lifecycle.md#deletion-methods-and-provenance)
instead of removing ciphertext. Bind the method and its verification criteria
to the decision, and record deletion provenance at the enforcing provider.
A hold that requires continued recoverability can make a deletion deadline
infeasible even if the ciphertext can remain. A hold that attaches after
admission is a conflict to surface; do not report both obligations met.
Expired data must not become usable again through restore or sync.

## Initial acceptance cases

The [draft Control vectors](../../../conformance/golden/control-draft.json)
exercise authority under the prior policy, exact approval and competing
revisions, external evaluator outcomes and obligations, private fallback,
joined input constraints, coarse ETA fallback and cadence, restore after
expiry, holds and cryptographic erasure. They check decisions, permitted
effects and disposition based on synthetic evidence. They make no runtime
qualification claim.

| Input | Required outcome |
|---|---|
| A policy update grants its proposer authority to approve that same update | Deny unless independently authorized under the prior policy. |
| Two ordinary edits would remove the last admin path together | The second must be evaluated against the combined effect and blocked; deliberate lockout remains representable. |
| An external evaluator returns allow with redaction, or returns indeterminate | Admit the first only along a qualified redaction path; the second supplies no admission. |
| A private window can render locally, but a fallback logs titles or stores thumbnails | Reject the fallback; retain the local route only if it meets actual audience and lifetime requirements. |
| Joined inputs have different audiences and deadlines | Apply restrictions from both unless an authorized release rule applies. |
| A recipient has a coarse ETA grant but requests live position or faster updates | Disclose only the permitted ETA and cadence. Do not reveal the raw position or substitute another projection. |
| A store holds data that must be deleted on close | If the hold forbids deletion, reject the placement. |
| A stale backup contains expired data | Refuse renewed access; report disposal separately. |
| Ciphertext remains, but every decryption path for the covered copies is verifiably gone | Satisfy a duty that permits cryptographic erasure; record that ciphertext remains. |
| A key is disabled, scheduled for deletion or still available in escrow | Do not report cryptographic erasure as complete; record the outstanding path or pending action. |
