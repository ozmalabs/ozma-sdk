# Draft core: attention and notifications

Intent describes what someone wants to happen. An **attention request**
describes what someone should be made aware of, when it matters and how much
interruption is warranted. Events, attention requests and presentations are
separate graph resources. A timer becoming due is an event; asking someone
to notice it is an attention request; a sound, toast or badge is one way of
presenting it. An attention request may also come directly from a person or
a standing intent, without a separate triggering event.

## Model

| Record | Meaning |
|---|---|
| **Attention request** | Scoped identity and revision; requesting authority, intended audience, reason, relevant event/intent references, permitted content and action links, urgency, useful delivery window and acknowledgement or escalation policy. |
| **Presentation** | A selected audience, surface and modality: for example a toast, badge, inbox item, sound, haptic cue or keyboard flash. Record the presentation's own identity, timing and disclosure bounds, including whether it was deferred, suppressed, grouped, or presented again at the user's request. |
| **Receipt** | Attributable evidence for a stage, such as provider acceptance, rendering, explicit acknowledgement or action. Retain only what its own lifecycle and audience allow. |

For an alarm tied to an ongoing condition, track the condition separately
from presentation and acknowledgement. A condition can clear before anybody
acknowledges it, and acknowledging an active alarm does not clear it. Define
what a subsequent recurrence does and which occurrence an acknowledgement
addresses. One recipient's acknowledgement resolves the request for others
only if the policy explicitly says it does.

A notification usually informs. An alarm can request repetition or
escalation until an explicit condition is met. A toast is a short-lived
presentation, and a badge can persist as a count or status marker. These
examples do not close the set of attention types or modalities. The same
request can select different presentations as context changes. A request for
urgent attention does not itself grant authority to bypass quiet hours or
interrupt someone else.

## Resolution and lifecycle

### Interaction intensity

Describe **what the interaction is for** (inform, suggest, ask, confirm,
warn, alarm) separately from **how much attention to claim now**. A question
may wait in an inbox; an alert can be a quiet indicator while someone is
already monitoring the condition. Record whether a response is optional or
blocks a particular operation, and when the information or decision expires.
A blocked operation can wait without interrupting the person.

Use the following ordered bands as a shared vocabulary for presentation.
They express an intended experience, not a requirement for a particular
modality or a numerical score.

| Band | What the person experiences | Example |
|---|---|---|
| Available on request | No unsolicited cue; status is available if sought. | “What are we waiting for?” returns the current download state. |
| Passive | An item waits for voluntary review on an authorized surface. | A private inbox holds “Should solo playback pause when you leave?” |
| At a suitable break | Ozma offers a suggestion or question at an agreed time or natural pause, within its useful window. | Offer the next Animal Shows episode after the credits. |
| Direct | Address the person now within the active interaction. Only the dependent operation waits for a required answer. | “Which game did you mean?” before arming a handoff. |
| Interrupting | Request a shift of focus from another activity while there is still time to act. | An opted-in kickoff alert interrupts the programme. |
| Persistent alarm | Repeat or escalate under an explicit policy until its stop condition, acknowledgement or expiry. | A user-set wake alarm repeats until dismissed. |

Choose the least disruptive band that can meet the need. Weigh cost of delay
against cost of interruption, confidence, audience, accessibility, current
activity and user preferences; use mesh defaults where no more specific
policy applies. A deadline approaching can justify reconsideration. Silence
alone does not promote a suggestion or unanswered question to an alarm. If
no permitted surface meets the deadline, record deferred, suppressed or
expired delivery rather than widening the audience or bypassing quiet hours.
Bindings with fewer levels may group bands only if they preserve timing,
disclosure and response requirements. Rendering a stronger cue is never proof
of consent. These bands are independent of the intent's now/later timing class.

**Basis.** McFarlane's [comparison of interruption coordination methods](https://interruptions.net/literature/McFarlane-HCI02_2.pdf)
distinguishes immediate, negotiated, mediated and scheduled interruptions;
these are options for *when* to present, not four urgency levels. Iqbal and
Horvitz's [field study of disruption and recovery](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/11/CHI_2007_Iqbal_Horvitz-1.pdf)
motivates accounting for the cost of resuming the interrupted task.
[Apple interruption levels](https://developer.apple.com/documentation/usernotifications/unnotificationinterruptionlevel)
and [Android notification channels](https://developer.android.com/develop/ui/compose/notifications/channels)
provide examples of platform delivery controls; honor their user settings and
entitlements. The six bands above are Ozma design choices, not an empirical scale.

**Acceptance:** on a shared speaker during a film, hold a private preference
question for later, present a requested kickoff cue once, and repeat a wake
alarm only under its own policy. Ignore the question through multiple room
changes: no escalation, playback change, or inferred preference should occur.

### The `notify` graph effect

`notify` issues an attention request through a bound attention service. It is a
provider-independent graph effect: a timer expiration, an alarm condition, a
provider state change, or the completion of another operation can all activate
the same effect. Inputs are the admitted audience and permitted content,
request identity, and any configured urgency, delivery window, or
acknowledgement policy. A workflow can use a fixed message or a permitted
projection of a preceding operation's result. The source does not select
presentation modalities or grant disclosure authority by emitting an event.

Bind each issued attention request to the effect and, when triggered, to its
source occurrence. A repeated delivery of the same occurrence must not create
a second request for the same effect. A later timer expiration or a newly
active alarm condition is a distinct occurrence. Return or record issuance
separately from delivery, presentation, and acknowledgement; an accepted
request does not establish that anyone heard or saw it. A foreground runner
may bind presentation directly to a terminal, but must not claim persistence,
delivery receipts, or repeat suppression that it does not provide.

| Workflow | Activation | Attention behavior |
|---|---|---|
| Countdown timer | The timer reaches its elapsed-time deadline | Issue one request for that expiration. Dismissing its presentation does not reset the timer. |
| Wake alarm or ongoing condition | A scheduled slot arrives or a condition becomes active | Issue a request for that occurrence. The alarm's policy may repeat, escalate, or stop presentations on acknowledgement, clearance, or expiry. |
| Provider availability | A scoped observation first satisfies the condition for this occurrence | Issue a request with an optional action, or continue with an effect already authorized by the workflow. A response to the notification starts a separately admitted action. |

These are independent of [temporal intent](temporal-intent.md): `notify` does
not start, stop, advance, or rearm a timer or alarm. A timer may activate an
effect without notifying, and a notification may have no timer. A graph that
asks for approval must wait for an explicit scoped response; issuing or
presenting the question is not confirmation.

### Presentation and disclosure

- Choose the least intrusive permitted presentation that can meet the
  requested urgency and delivery window. Consider recipient preferences,
  accessibility, available surfaces, focus, quiet hours and whether a
  surface is shared. If cross-device attention context is unavailable, do
  not claim to know whether a person is present or paying attention.
- Apply [disclosure apertures](control.md#disclosure-apertures-and-grain) to
  each presentation and its metadata. A shared display may show “private
  alert” while an unlocked personal device can show the permitted detail.
  A badge count, sound or flash can itself disclose an event. A fallback
  must preserve the audience and disclosure bounds; a new audience or
  escalation route needs its own authorization.
- Keep event occurrence, queueing, delivery, presentation, acknowledgement,
  dismissal and action completion distinct. Rendering a toast does not
  prove the person noticed it; dismissal does not complete the underlying
  task. An action button initiates a separately admitted intent.
- Define what survives acknowledgement, cancellation or expiry: pending
  presentations, repetition and escalation should stop as their policy
  requires. Use stable occurrence and presentation identities to handle
  retries and group related cues without losing important distinctions.
  Keep the delivery deadline separate from any permitted inbox or audit
  retention; stale alerts must not alert anew merely because a device
  reconnects or a source event is replayed.
- Group only within a compatible audience and disclosure scope. A grouped
  notification retains its member references; dismissing or acknowledging
  the group must not implicitly acknowledge every underlying alarm. An
  attention request's urgency is separate from permission to interrupt, and
  both are separate from the modality a provider can deliver. Preserve the
  provider's actual capabilities, including if it cannot report rendering,
independently cancel delivery, or retract a delivered message.

### Progress, blockers, and final outcomes

For a time-sensitive intent, acknowledge promptly, then report what changes
the recipient's decision: a meaningful blocker, a credible estimate that
crosses a useful-time boundary, a need for input, or a final outcome. Do not
make the person wait for the provider to finish before giving an actionable
status. Deliver the latest relevant status instead of replaying each polling
sample; repeated observations with no decision change need not interrupt the
recipient. Use distinct references for subsequent milestones so deduplicating
polls does not hide a later outcome.

An interaction may return a **stream of updates** correlated to one intent
occurrence. Acknowledge promptly, then emit typed milestones as evidence
becomes available: accepted, blocked, estimate available or revised, needs
input, and final outcome. Identify each update and its evidence time; a
correction refers to the earlier claim it supersedes. An estimate update is
not a new execution or a final result. Distinguish semantic updates from
chunks of text or audio used to render a single update.

The interaction surface may present successive milestones while the user is
still engaged, without holding a microphone open or filling the gap with
speech. If the interaction ends, fulfillment can continue within its grant;
present later updates through a separately authorized attention route. A
disconnected presentation surface does not cancel execution, and reconnecting
does not replay stale spoken updates or repeat side effects. Where a binding
supports resume, use the latest qualified status and a cursor or update
identity to suppress duplicate presentation.

### Optional questions about future behavior

Ozma can also initiate an **improvement offer** when there is no unresolved
question. For example, after the listener repeatedly chooses the local radio
feed for a game: “You’ve chosen local commentary for the last three games.
When you say ‘put the game on’, should I assume you want local commentary if
it’s available?” Use evidence attributable to this listener and explain the
practical change. The choices justify offering a default; they do not establish
one. If a stated preference already explains those choices, use it rather
than asking the listener to confirm it again.

Distinguish a suggestion (“Local commentary is available”), a one-time offer
(“Switch to it for this game?”), and a proposed default (“Prefer it for future
games?”). A reply applies only to the offer it answers. “Just tonight” leaves
the default alone; “only for home games” narrows it. An accepted default is
reviewable and removable and may still be overridden in a particular request.
Present an optional improvement at a suitable break or in the user's inbox
when its expected benefit justifies the attention cost. A declined offer
leaves the current activity alone; honor dismissal and suppression across
equivalent rewordings of the same proposal.

#### Helping someone discover a useful capability

A person can value an outcome without knowing which feature delivers it.
Use three kinds of evidence when deciding whether to offer help:

- **General human preferences** can suggest possibilities: for example, people
  may value resuming an activity without reconstructing where they left off.
  Treat this as a hypothesis; someone with no usage history can still benefit
  from a timely offer tied to their current goal.
- **Stated preferences** describe what this person wants in a particular
  context. Honor “I like to pick the show myself” even if automating that
  choice would save steps. A different offer, such as remembering the last
  episode of each show, may suit the same person.
- **Revealed preferences** are tentative interpretations of attributable
  choices among options the person could reasonably use. Repeatedly browsing
  several series may reflect enjoyment, or simply the only familiar route to
  an unwatched episode. Non-use alone says little about an undiscovered feature.

Compare the likely benefit over future uses with the attention needed to
notice, understand, set up, and possibly undo the suggestion. Include the cost
of getting it wrong. A useful offer does the discovery and setup work: after
the evening's viewing, “Want me to gather these zoo and vet shows into Animal
Shows? You could ask what's next or keep choosing the show yourself.” Offer a
preview if that makes the choice easier. Saving the list does not also enable
autoplay. Present only if the capability is available in the person's setup.
When several improvements qualify, prefer the one most useful to the person;
success is less unwanted effort or a better outcome, not more features enabled.

Apply the [core preference rules](temporal-intent.md#personal-interpretation-preferences)
when weighting evidence. Under the [data lifecycle rules](security-and-data-lifecycle.md#data-scope-provenance-and-lifetime),
permission to view household history does not permit using it to learn about a
person, retaining the inference, or disclosing its rationale by implication.
Bind an evidence-backed offer to permitted source and derivation references,
purpose, audience, and applicability window. Check them at derivation, before
each presentation, and when accepting a reply. If evidence expires or its use
is revoked, withdraw the offer and dispose of derived data as required; a late
acceptance cannot commit its effect. Evaluate a fresh explicit request
independently. A separately authorized, explicitly stated preference has its
own lifecycle. Retain only permitted suppression and audit data.

#### Recording a future preference decision

“Should I pause this now?” asks for a decision about the current occurrence.
“When you leave the room during solo playback, would you like me to pause it?”
asks the owner to define a preference for **future** occurrences. Mark the
second as optional and nonblocking. Continue the current session under its
existing policy. An unanswered question supplies neither a preference nor a
grant, and leaving the room again must not generate a fresh prompt each time.

Queue the proposal for a private, permitted surface the owner can review at
leisure. Bind its identity to the owner, proposed trigger, effect, and scope
(for example, solo rather than shared playback). Permit an answer, refinement,
dismissal, or “don't ask again.” An attributable answer such as “yes, but
only when I'm watching alone” can install that scoped, stated preference. It
does not pause the current session retroactively. If the owner has since set
a conflicting rule, retire or revise the proposal rather than overwriting
the newer choice with a late reply.

### Clarify first or act with easy correction

For a plausible but uncertain interpretation, weigh the cost of asking
against the cost of being wrong and of undoing the effect. Use [switching
cost](fabric-assurance.md#cost-of-switching) for both the proposed effect and
its correction. There is no single confidence threshold across all intents.
If the candidate is sufficiently supported under policy and the change is
low-cost, reversible, and already authorized, act and briefly name the
assumption or offer an easy correction. The intended path requires no reply:
silence is neither acknowledgement nor new authorization. If the cost is
material or unknown and the interpretation is weak, ask a focused question
before committing the effect. Mandatory grants and explicit confirmations
still apply regardless of confidence or cost.

For example, starting a likely artist mix on an idle personal speaker may
be easy to correct: “Playing Simon & Garfunkel. If you meant the album, say
so.” A movie might take over a shared screen, wake equipment, or start an
expensive stream. If the title is uncertain, ask which edition first. The
decision follows the current cost, not the media kind: music can also be
disruptive on an occupied shared speaker, and movie playback can be cheap
on an idle personal screen.

Use the [timing classification](temporal-intent.md#classifying-timing-across-domains)
to choose what the notification offers. For **now**, give concise status if
needed. For **a bit later**, offer a way to do something else or receive a
reminder. For **a different time**, an authorized readiness notification can
name the original goal and offer to resume it. Close the immediate occurrence
when its effective latest useful time passes. The classifications do not
schedule mandatory interruptions or override quiet hours and audience policy.

Describe three things when relevant: what happened to the requested outcome,
what work remains outstanding, and what the person can do next. For an
estimate, say what it measures and use a range or qualify its uncertainty when
the evidence warrants it. An unknown or stale estimate is not zero or an
assurance. A final status for the current occurrence can coexist with a
background request; when that request later becomes ready, notify again if
authorized and useful. A completion alert does not authorize a late action.

### Delay, snooze and replay

- **Delay** defers a first or pending presentation, for example “show it when
  my call ends.” Record what releases the delay, a deadline, and what to do
  if the release condition never arrives. Apply current authority and context
  when the presentation becomes due.
- **Snooze** is an explicit request to present a pending alarm again later.
  It changes the presentation schedule, without moving the original timer
  or claiming the underlying task is complete. Keep snooze distinct from
  automatic repetition and escalation.
- **Replay** is an explicitly requested new presentation of a previous
  alarm or notification. Link it to the original request and occurrence;
  preserve the original event time and record a new presentation time.
  Replay alone does not rerun the original effect, undo acknowledgement,
  or restart escalation. Rearming an alarm is a separate operation.

The initial delivery window and the authorized replay window can differ.
An alarm may be too late to interrupt automatically but still available for
manual replay. Re-evaluate disclosure, audience and surface at replay time.
Replay cannot restore an expired grant or recreate content disposed of under
its lifecycle. If only a permitted summary remains, present it as a summary;
if nothing is available to share, report that instead.

An inbox history view, a replay, and recovery after reconnect are separate.
History is a read under the current aperture. Replay is an explicitly
requested presentation. Reconnect may refresh the set of active or retained
conditions without firing any old cue. A new escalation after reconnect
needs a still-valid policy and occurrence, rather than historical delivery
being interpreted as a new condition.

## Existing systems and available mechanisms

| System or standard | Useful precedent and its limit |
|---|---|
| [OPC UA Part 9: Alarms & Conditions](https://reference.opcfoundation.org/specs/OPC-10000-9) | Separate condition state from acknowledgement, shelving and suppression. Condition refresh can rebuild a client's view of retained conditions. Borrow that for persistent alarms; refresh is neither replay nor a new alarm. |
| [PagerDuty incidents](https://docs.pagerduty.com/incident-management/incidents/overview) and [Prometheus Alertmanager](https://prometheus.io/docs/alerting/latest/alertmanager/) | PagerDuty separates triggered, acknowledged and resolved and models escalation. Alertmanager deduplicates, groups and routes alerts, with silences and inhibition. Borrow these as separate operations; suppression or grouping does not resolve the source condition. |
| [Android notification channels](https://developer.android.com/develop/ui/compose/notifications/channels), [Android history and snooze](https://support.google.com/android/answer/9079661?hl=en), and [Apple interruption levels](https://developer.apple.com/documentation/usernotifications/unnotificationinterruptionlevel) | Platforms supply user-controlled presentation, importance, deferral and review mechanisms, with stronger interruption treated separately. Adapt to each platform's actual controls. History availability is not portable replay or proof that the user saw the alert. |
| [Desktop Notifications](https://specifications.freedesktop.org/notification/latest/) and [WHATWG Notifications](https://notifications.spec.whatwg.org/) | Replacement or coalescing, close and action mechanisms can implement presentations. Native identifiers and callbacks are scoped to a provider; a dismissal or replacement is not a source acknowledgement or proof of receipt. |
| [Home Assistant actionable notifications](https://companion.home-assistant.io/docs/notifications/actionable-notifications/) | A notification can carry distinct actions, including explicit snooze. Treat each callback as an input that resolves to the right request and occurrence; admit any ensuing action under current policy. |
| [WAI-ARIA alert pattern](https://www.w3.org/WAI/ARIA/apg/patterns/alert/) | Alerts should be perceivable without taking keyboard focus; alerts that disappear too quickly or interrupt too often can be inaccessible. Provide a permitted way to review important notices and use a different interaction when a response is required. |

These are adapter and design precedents, not a requirement to implement one
provider's state machine or a claim of interoperability.

The [incident response profile](../profiles/incident-response.md) specializes
this model for on-call schedules, paging, escalation and coordinated response.
The [communication profile](../profiles/communication.md) separates call
ringing and message alerts from admission to the conversation or live media.

## Examples

- **Doorbell:** show a private cue at the active desk and flash the permitted
  keyboard. A shared screen gets no visitor image unless authorized. A
  second cue is another presentation of the same request, not a second ring.
- **Timer:** a brief sound and toast may suffice. If the timer requires
  acknowledgement, clear the alarm on the defined acknowledgement, rather
  than treating the disappearance of the toast as success.
- **Missed alarm:** “Play the workshop alarm again” can present the retained
  alarm as a replay of the earlier event, without claiming the sensor just
  tripped or re-running any associated automation.
- **Build failure:** group duplicate messages into one badge or inbox entry;
  the entry can link to logs only for a recipient authorized to read them.

## Initial acceptance cases

- A condition clears without acknowledgement, then recurs. Keep the prior
  occurrence distinguishable and apply the recurrence policy to the new one.
- Silence or snooze an active alarm. Stop or defer the selected presentation
  without resolving the condition or acknowledging it for another recipient.
- Reconnect after an expired automatic delivery window. Refresh the permitted
  view without a stale cue; allow a separately authorized manual replay if
  content is still retained. Replay neither reopens escalation nor reruns an
  action, and denied or deleted content does not reappear.
- A provider can post a toast but cannot confirm it was rendered. Report the
  strongest available evidence; do not record “seen.” A grouped cue or an
  action callback must not bypass the active disclosure or admission checks.
