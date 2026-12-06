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
