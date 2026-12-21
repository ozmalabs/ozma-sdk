# Printing profile (draft)

## Status and scope

This is a normative draft for governed print submission, tracking and operator
control. It specifies identities and truthful state, not a printer implementation.
A conforming implementation MUST distinguish intent, local delivery, provider
acceptance and observed physical outcome. A queue acknowledgement is not proof
that paper was produced. The terms MUST, SHOULD and MAY are normative.

Browser `window.print()` and equivalent system print dialogs are outside the
governed spool. They may hand rendered content to an OS dialog whose settings,
identity, retry, retention and outcome are not controlled here. A product MUST
label that path as unmanaged and MUST NOT report its dialog return as provider
acceptance or physical completion. Governed submission requires a host spool
component able to persist the request, enforce authority and record provider
observations.

## Identities and representations

A print request MUST retain distinct, stable identities:

* **source identity**: immutable source/version reference and cryptographic
  digest (or an explicit non-content reference plus version validator);
* **render identity**: renderer/version, normalized options and output digest;
* **ticket identity**: immutable requested media, sides, copies, collation,
  ranges, color, orientation and finishing options, with explicit defaults;
* **logical job identity**: client-generated stable ID for one user-authorized
  intent, unchanged across delivery retries;
* **queue identity**: local queue and durable record ID;
* **attempt identity**: unique ID for each provider submission attempt;
* **provider job identity**: provider/printer scope plus returned job URI/ID;
* **observation identity**: unique source, sequence/time and payload digest for
  each provider event or poll result.

Never equate IDs from different namespaces. A provider job ID may be reused or
scoped to one printer; it MUST be stored with provider and printer identity.
A request digest MUST bind source digest, rendered digest, ticket, target and
relevant policy version. Mutating any of these creates a new logical job or
explicitly versioned intent, not a silent retry.

The spool SHOULD persist source bytes or a content-addressed durable reference
until submission has a reconciled outcome. Rendered bytes MUST be immutable for
an attempt and retained long enough to safely retry or reconcile. Record the
render format/MIME type, byte length, digest, page count when known, and renderer
provenance. Page count is an estimate unless established by the document
representation; do not infer printed pages from it.

A provider adapter SHOULD use a versioned envelope such as:

```json
{
  "schema": "ozma.print.job/v1",
  "job_id": "urn:uuid:…",
  "request_digest": "sha256:…",
  "source": {"id": "doc:42", "version": "rev-9", "digest": "sha256:…"},
  "render": {"id": "render:…", "format": "application/pdf", "digest": "sha256:…", "pages": 8},
  "ticket": {"media": "iso_a4_210x297mm", "sides": "two-sided-long-edge", "copies": 2, "collated": true, "ranges": [[1,8]]},
  "target": {"provider": "ipp", "printer_uri": "ipp://print.example/ipp/print"},
  "authority": {"actor": "user:…", "grant": "grant:…", "policy_version": "…"},
  "created_at": "…"
}
```

This is an illustrative envelope, not a wire-compatible IPP message. Credentials,
access tokens and document content MUST NOT appear in logs or general-purpose
queue notifications.

## Discovery, authority and capability validation

Discovery is advisory: DNS-SD, IPP attributes, CUPS listings and cached device
records identify candidates and reported capabilities, not permission to print
or proof of current availability. The user or policy MUST select an authorized
target. Before render and again before provider submission, validate current
authority, destination, ticket and applicable privacy policy. Discovery data
MUST have freshness/provenance and be refreshed before execution where possible.

The adapter MUST compare requested attributes with current printer capabilities
and report unsupported, unknown and substituted values separately. It MUST NOT
silently downgrade duplex, media, color, copies, collation or finishing. A
provider-accepted job with substitutions is not fulfillment of the original
ticket. Either reject it or obtain explicit authorization for a revised ticket
and digest. Unknown capabilities are not evidence of support.

## IPP and CUPS mapping

For IPP, map destination to printer URI, rendered document bytes to
`Print-Job` or `Create-Job` followed by `Send-Document`, and ticket fields to
standard IPP job-template attributes. Follow IPP/1.1 semantics in RFC 8010
(transport/encoding) and RFC 8011 (model/operations/attributes); use encrypted,
authenticated transport and authorization appropriate to deployment. A successful
IPP response establishes provider acceptance and returns a provider job
identity, not physical completion. Map `Get-Printer-Attributes`,
`Get-Job-Attributes`, `Get-Jobs`, `Cancel-Job`, `Hold-Job` and `Release-Job`
where supported; preserve raw status-reasons and unknown extension attributes.

IPP Everywhere is a capability/format profile, not a guarantee that every
printer implements every optional feature. Select a mutually supported document
format and ticket attributes from current reported capabilities. CUPS may be the
local submission/provider boundary; a CUPS job ID is scoped to that CUPS server
and MUST NOT be treated as a printer's physical job identity. Record both CUPS
and downstream identities when available. A CUPS acceptance or completed state
can still be weaker than independently observed physical output.

## Queue state, attempts and ambiguity

Persist logical intent before dispatch. Model at least `ready`, `held`,
`submitting`, `accepted`, `processing`, `completed`, `canceled`, `failed`, and
`unknown`; keep attempt state separately. Append observations rather than
rewriting history. State transitions MUST be justified by evidence and retain
provider raw status, timestamp, source and freshness. `unknown` is a first-class
outcome, not failure and not permission to resubmit.

A timeout or disconnect after submission may occur after the provider accepted
some or all bytes. On reconnect, first reconcile using the known provider job
identity, client job name/request token where supported, provider job list and
stored observations. If acceptance cannot be determined, mark the attempt
ambiguous and require provider-specific reconciliation or an authorized
operator decision. Do not blindly retry a non-idempotent submission. Retry only
when non-acceptance is established, or the provider offers a documented
idempotency/deduplication mechanism and the same logical request key is reused.
Each actual resubmission gets a new attempt ID and is linked to the old attempt.

Cancellation is a request, not a fact. Record requested/accepted/observed
cancellation separately. Cancellation after provider acceptance may race with
printing or be unsupported; it MUST NOT be represented as preventing output
unless evidence supports that conclusion. Holding a local queue item prevents
new submission only. Provider hold and release require provider confirmation
and may be unsupported once processing begins.

Queue reorder is advisory until dispatch and MUST be applied only to jobs not
yet accepted by the provider. Preemptive reorder or displacement of an accepted
job requires explicit provider support and confirmation; do not claim a physical
job was moved merely because local order changed. Pages, duplex sheets,
collated copies and finishing can be interleaved or buffered by a provider.
The spool MUST NOT reorder individual pages, split copies, or infer safe
preemption from page count. Such operations require provider-defined semantics
and preserved ticket/copy/collation boundaries. If constraints cannot be proven,
reject the operation or leave order unchanged.

Progress MUST be reported only from observations with defined semantics. Queue
position is not progress; bytes transferred are not pages printed; a provider
`processing` state is not proof of paper output. Report units, source and
observation time, and distinguish estimates from counters. Completion evidence
SHOULD include provider terminal status and, where available, output counters
or an independently observed device signal. Do not fabricate paper, quality,
privacy, secure-erasure or safety claims from a status label.

## Privacy, retention and audit

Print content may contain sensitive data. Apply least-privilege access, transport
protection, tenant isolation and access auditing to source, rendered bytes,
ticket and provider credentials. Minimize content copies and metadata; redact
recipient names and document titles from routine logs. Define configurable
retention for source, render, queue records, observations and audit evidence
separately. Deletion from the spool does not imply deletion from CUPS, a printer,
provider backups or physical output. Retain identity tombstones and digests only
as long as justified by audit and replay policy. Never retain credentials in
job records, checkpoints or diagnostic exports.

## Qualification scenarios

A deployment claiming conformance MUST qualify and document, for each provider
and printer class:

1. Capability discovery freshness, unsupported and unknown ticket fields, and
   explicit rejection/substitution behavior.
2. Stable identity and duplicate submission after timeout at every boundary:
   before request, during body transfer, after provider acceptance and before
   response receipt.
3. Disconnect/reconnect reconciliation, provider job-ID scope/reuse, stale
   observations and provider restart or job-history expiry.
4. Cancellation and hold before acceptance, while queued, while processing,
   after completion, and where unsupported; verify states are not overstated.
5. Reorder/preemption constraints with multi-page documents, duplex, collated
   copies and provider buffering; demonstrate refusal where semantics are
   unavailable.
6. Accurate progress and terminal evidence, including stale/offline devices,
   paper/consumable errors and ambiguous physical outcomes.
7. Authority revocation between enqueue and submit, privacy access controls,
   retention expiry and redaction of logs/exports.

Qualification proves behavior only for the tested provider configuration and
conditions. No software status alone proves safe operation or guaranteed
physical delivery.
