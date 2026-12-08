# Draft profile: incident response

**Product target:** feature parity with PagerDuty for incident operations.
This profile defines common semantics for the [attention](../core/attention.md),
[temporal intent](../core/temporal-intent.md), and [Control](../core/control.md)
models. The runtime [parity plan](https://github.com/ozmalabs/ozma/blob/main/docs/incident-response-parity.md)
tracks product capabilities separately. This is a draft, with no runtime or
wire compatibility claim.

## Incident domain and response scale

An incident is a scoped situation someone has chosen or authorized Ozma to
track and respond to. It is not limited to outages, IT services, or adverse
conditions. A freezer warming, a missed check-in, an unavailable home server,
or a declared building emergency can all use the same lifecycle, with their
own evidence, authority and outcomes. An unusual event is not automatically
an incident; an explicit declaration or applicable policy makes that decision.

Response assignment can be direct to a person, to an authorized role, or
through a roster. No roster is required. A home server can notify its owner;
the same owner can add a shared household rota, a weekend override, or an
escalation path when useful. A situation can also be recorded without paging
anyone if the policy permits. Where a roster is used, qualify it under the
on-call rules below.

## Observation from outside the subject

The graph can correlate a subject's own report with observations from other
nodes, services and vantage points. The subject need not be online for an
authorized observer to report it unreachable. Model each observation's
source, vantage, path or dependency, timing, coverage and subject
incarnation. An external probe may depend on the same router, link or power
source as another observer; do not treat correlated failure as independent
confirmation. Policy decides what evidence can support declaration or
resolution and when uncertainty must remain visible.

For example, when a home server stops reporting, a local peer might still
reach it while a remote peer cannot. That supports a different assessment
from both peers losing reachability; neither proves by itself that the
server has failed. Incident creation and notification must respect the
observers' authority, disclosure limits and ability to reach the recipient.

## Separate operational state from attention

- A **signal** is a source event. An **alert** is the attributable result of
  interpreting it under a rule. An **incident** owns response state and can
  group multiple alerts. Deduplication, alert grouping, and merging incidents
  are distinct operations; preserve source references and prior history.
- Use `triggered`, `acknowledged` and `resolved` as baseline response states.
  Acknowledgement is a responder taking responsibility, not proof that the
  source condition cleared. Resolution records who or what resolved it and
  why. A new signal after resolution is evaluated under an explicit recurrence
  policy. Dismissing, snoozing or replaying a notification does not by itself
  change the incident. Acknowledgement timeout and renewed escalation are
  separate policy choices.
- Record the responsible scope and, when applicable, the owning service,
  responders, severity, paging urgency and escalation policy revision
  separately. Severity can affect policy;
  it does not authorize an interruption. Track stakeholder updates, public
  status and internal incident evidence with separate audiences.

## On-call and escalation

Schedules need named timezones, rotation rules, handoffs, overrides, and
explicit coverage gaps. Historical coverage must be explainable from the
schedule and override revisions in force. At each escalation step, resolve
the eligible responders under its pinned or live schedule policy, apply
current authorization and availability, then create scoped attention
requests. Specify who can claim or reassign the incident, whether step targets
are parallel or ordered, what stops paging, and when escalation repeats or
expires. Report delivery failure, no coverage and exhaustion separately.

Persist timers and transition identities. A race between acknowledgement
and escalation needs an authoritative ordering; pending sends must recheck
the current state before dispatch. Provider retries must not generate a new
incident or duplicate a response action. A queued page that could not be
recalled after acknowledgement remains a delivery outcome, not a new stage.

## Response and reporting

Allow manual and policy-driven declaration; attach timelines, responder
requests, authorized actions, status updates and post-incident reviews.
Record approvals and results for runbook execution as separate intents and
effects. On-call assignment, receipt of a page and incident ownership are not
grants to run a remediation. Reports such as time to acknowledge or resolve
derive from the authorized incident timeline and must disclose their cohort,
time basis and missing evidence. A public status update must not expose the
internal timeline by default.

## Direct-owner draft conformance

The [direct-owner vectors](../../../conformance/golden/incident-direct-owner-draft.json)
pin one subject incarnation and an authorized owner, without a roster or
escalation. A single attributable negative reachability report can trigger
this policy. The notice reports reachability from an observer. It does not
assert that the server failed. Coverage uses a fixed freshness window and the
declared dependencies; missing vantage points and shared paths limit the
assessment. Retry identity is scoped to the source, and this policy creates a
linked new incident only for a new failure after resolution.

The replay checkpoints state via JSON and uses synthetic delivery outcomes.
It exercises deduplication and recovery of the same pending delivery, and the
recheck before dispatch after acknowledgement. It does not qualify durable
runtime commits, the crash window between a send and its receipt, a real
notification channel, or a PagerDuty wire integration.
