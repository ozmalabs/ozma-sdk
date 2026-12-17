# Draft core: temporal intent

This section specializes the [common lifecycle](reference.md). Request,
intent, occurrence, and effect need separate lifetimes. An ephemeral request
can install a standing definition; a standing definition can produce brief
effects. Applying a one-shot state transition does not schedule its reversal
or reassert it indefinitely.

## Temporal boundaries

- **Request:** window in which an incoming request can be admitted or retried.
  Installing an automation or timer is distinct from delivering its effect.
- **Intent:** versioned one-shot, bounded or standing expression. Activation
  can use elapsed time, civil time, recurrence, an event, or a declared guard.
  Record time zone and recurrence rules when civil-time interpretation matters.
- **Occurrence:** execution opportunity for one intent revision and activation.
  Use stable identity for the scheduled slot or source-qualified event. Pin
  the timing inputs, policy and evidence admissible at the decision cutoff.
  Do not use an ingestion timestamp as a substitute for when an event happened
  or when the deciding actor had access to it.
- **Effect:** separately scoped attempt, duration or verification window.
  Define missed events, overlap, expiry and cancellation where applicable.
  Releasing an active effect is distinct from cancelling future activations.

## Admission, composition, and history

A timer or a scheduled alarm defines when an occurrence becomes eligible.
An alarm may also be driven by a condition becoming active. Either may
activate the [generic `notify` effect](attention.md#the-notify-graph-effect)
with its own audience, delivery window, and acknowledgement policy. Pausing,
resetting, or cancelling a timer changes the temporal definition or future
activations; snoozing or dismissing a presentation changes the attention
lifecycle. Record which operation the caller requested and which occurrence
it applies to.

Installing a schedule does not confer fresh user authentication or unlimited
execution authority. Apply the applicable rules to effects and targets at
occurrence time. Serialize ownership as required by the effect policy; a
failover preference cannot waive an exclusive-write guarantee. Duplicate
delivery and unknown application results are different: safe occurrence
deduplication does not prove an actuator can be retried after an ambiguous
response.

Composite intents can require steps together or permit partial completion.
Preserve each step's result and stable references. A reminder dismissal is
not completion unless the definition says so. For a deadline guard, distinguish
known incomplete from missing or unavailable completion evidence; absence
can satisfy an explicit guard only within established coverage. Late evidence
can support a new assessment without changing the prior decision's inputs.

A standing preference is an intent scoped to its owner and application. A
preference can affect interpretation or presentation without changing the
observed fact. Once an accepted effect includes a resolved quantity, changing
units or locale must not rewrite that quantity. Defaults for calendar policy,
overlap, display units and fallback are replaceable where the intent and
enforced policy permit. The SDK does not mandate a scheduler or dialogue
engine.

### Revising an active intent

An amendment creates an immutable successor revision. Keep the activation's
stable occurrence identity and its original revision; record which revision
governs future steps and pin each decision and attempt to its effective
revision. A new activation gets a new occurrence. A route change alone is
[replanning](intent-planning.md#replanning-and-qualification).

Apply an authorized amendment against the effective revision at the owning
authority. Preserve unchanged goals, limits, confirmed effects and independently
authorized work. Retire superseded questions and uncommitted steps. Recheck
authority and evidence for replacement steps. Fence superseded dispatches at
the effect owner; reconcile already dispatched or externally armed work before
declaring it withdrawn or starting a conflicting replacement. An unknown
withdrawal is a residual. Keep prior receipts and report races against the
amendment honestly. Deduplicate events across retries; a revision does not
replay effects or extend a deadline unless the amendment changes it.

For “keep Animal Shows on; just tell me when the game starts,” preserve the
playlist session and fixture, withdraw the pending switch, and admit a cue
under its own audience and delivery policy. Losing the TV removes authority
to switch it; it need not revoke an independently authorized personal cue.

### Personal interpretation preferences

A person may define a versioned mapping from their phrasing to a typed intent
with resolved subjects and parameters. The mapping can supply an outcome more
specific than the ordinary interpretation of the phrase. Keep a subject alias,
a phrase-to-intent mapping, and a default for how to fulfill an underspecified
intent distinct. Apply only mappings available to the authorized profile or
explicitly shared context. Preserve explicit current qualifiers and resolve
conflicts rather than silently weakening them. A mapping is an interpretation
preference, not a grant. Allow the owner to inspect, revise and remove it.

A correction changes the current interpretation. When attributable to a
profile that allows learning, retain it separately as **correction-indicated
preference evidence** for future requests, scoped to what was actually
corrected. “I meant the album” can inform the interpretation of a similar
phrase; it does not establish that the person always prefers albums. “From now
on, play that album when I say Spunkel” explicitly states a standing
preference and can be installed as such. Distinguish a correction of a
temporary fact or one-off choice from evidence of a reusable preference.

Resolve an explicit instruction for the current occurrence first. For defaults
in the same applicable scope, give a stated preference precedence over
correction-indicated or other revealed evidence. Attributable evidence may
support an optional improvement offer or, under a declared policy, break a tie
among already-authorized, low-cost choices for the current occurrence. Weight
compatible evidence by scope, recency, consistency and usable alternatives.
General expectations can generate offers; they are not personal evidence.
A declared mesh default is a policy fallback. Repetition, silence and non-use
never install a standing default. An attributable explicit choice or scoped
acceptance can.

Keep the source and provisional status inspectable and allow the person to
edit, forget, or explicitly adopt it. Do not learn across users from an
unattributed shared-surface action. A learned preference cannot expand
authority or override a requirement. See [improvement offers](attention.md#optional-questions-about-future-behavior)
for evidence and acceptance lifecycles.

Fulfillment defaults may use a declared selection policy, including weighted
variation when permitted. Keep the selected result or the inputs necessary to
reproduce it for the occurrence; retrying that occurrence must not silently
select a different outcome. A new occurrence may select differently.

### Ongoing relations and implied intent

A standing intent can describe a relationship to maintain. Keep its owner,
activation conditions, desired relation, scope, exceptions and revision stable
while the resources that fulfill it change. Record each proposed transition
against the same intent, with the observations and grants that justified it.
Distinguish inferring **how to continue a known goal** from inferring **that
the person has a new goal**. Getting up is evidence of movement. It can leave
several interpretations open: a brief absence, a change of room, or the end
of an activity. It does not itself install a follow-me rule or cancel playback.

- **“My music should follow me.”** While the owner's personal listening session
  is active, preserve its queue and position as the owner changes rooms. A
  chair becoming empty does not identify a destination. Once attributable,
  sufficiently fresh evidence places the listener in another room, consider
  its eligible outputs, other listeners and current playback. Headphones may
  already satisfy the relation with no switch. Do not silence a shared source
  solely because one listener left. Apply dwell or hysteresis appropriate to
  the cost of a mistaken handoff; re-evaluate when evidence changes.
- **“I prefer lights no lighter than 70%.”** If confirmed to mean a dimmer
  ceiling, bind it as an upper bound in applicable occupied rooms. A light at
  40% already satisfies it; an off light need not turn on. Distinguish room
  brightening, device-level brightness and measured illuminance when that
  difference affects fulfillment. Preserve a more specific instruction such
  as “brighter here for reading” with its scope and lifetime. A preference
  alone does not give its owner control of a shared room.

Evaluate candidate continuations using both confidence in the observation
and confidence in its interpretation. Compare acting, holding the current
state, asking, and deferring under the [cost of switching](fabric-assurance.md#cost-of-switching)
and the [cost of asking](attention.md#clarify-first-or-act-with-easy-correction).
Use only permitted presence evidence. A temporary override or deliberate
manual adjustment should not trigger a tug-of-war with the reconciler.
Explain which standing relation, observations and exception led to a change;
allow the owner to pause or revise the relation independently of its current
effect. Test transient absence, uncertain identity, already-satisfied goals,
shared-room conflicts, and a manual override before enabling unattended use.

### Standing follow-up intents

A person can install a standing intent in ordinary language, such as “Every
time I download a movie, autoplay it.” Record the authorized owner, qualifying
subjects and event sources, the effect, target or target-selection policy,
overlap behavior, and validity. Resolve or clarify consequential gaps before
installing it; for example, which display to use and whether existing playback
may be interrupted. A rule scoped to the person's requests must not fire on
another household member's request, an unrelated library import, or a
historical item replayed on reconnect.

For this rule the activation is the requested movie becoming playable, not
the request being accepted or bytes finishing transfer. Correlate the event
to that user's acquisition and deduplicate activation by standing revision
and qualified occurrence. Evaluate current authority, target availability and
interruption policy at execution time. If autoplay cannot be admitted, offer
playback through an authorized attention route when the rule permits it.
Installing autoplay does not authorize acquiring media or starting playback on
every display. The owner can inspect, pause, revise or remove the rule;
pausing it stops future activations without canceling downloads or implying a
separate stop command for a movie already playing.

## Fulfillment windows and outcomes

An intent names the user's outcome, not the operation the system happens to
offer. “Play this movie” asks for playback to start, not a download request
to be accepted. For time-sensitive intent, record the time origin, preferred
fulfillment target, latest useful time, and what, if anything, may continue
after that time. Identify whether each limit was spoken, configured, or
defaulted by a named policy. Resolve relative times once per occurrence; a
retry, delayed reply, or improved estimate does not extend the original
window. An explicit “when available” can authorize a separate bounded
continuation with its own expiry, destination, and applicable controls.

### Classifying timing across domains

An unscheduled request for an outcome ordinarily means **now**. Preserve the
requested timing separately from the estimated or observed fulfillment timing.
Classify fulfillment relative to the original occurrence's time origin and
its effective policy:

| Classification | Starting default | Relationship to the current activity |
|---|---|---|
| **Now** | Up to and including 10 minutes | The same activity, with room for a short wait such as making coffee. |
| **A bit later** | Over 10 minutes, up to and including 30 minutes | A short deferral: the person might do another task first and still expect to return. |
| **A different time** | Over 30 minutes | The person may have moved on. Treat readiness as an opportunity to resume, subject to continuation and attention policy. |

A forecast of “a bit later” does not change a request for “now.” An absent
or stale estimate is unknown; an estimate spanning a boundary should retain
that uncertainty. Record the actual fulfillment class when there is evidence
of the effect. These classes describe timing relative to the request; they
do not assert a person's mental state, set a hard deadline by themselves,
or authorize moving an effect to a different time. The policy for ordinary
immediate requests can use the second boundary as the latest useful time;
explicit deadlines and separately admitted continuations remain distinct.
Neither boundary delays an effect that can already be fulfilled.

The starting boundaries apply across domains when no more specific timing
applies. A user may prefer different limits by activity;
a mesh may provide its own defaults, including shared-context defaults when
there is no applicable user preference. Use explicit timing first, then the
applicable user preference, then the applicable mesh default, then the product
default. Apply governing constraints independently; a time preference is not
a grant to extend authorization. Pin the effective values, source and policy
revision to the occurrence. A settings change applies to subsequent
occurrences unless an authorized revision explicitly changes a pending one.
Scheduled, urgent, safety-critical, and standing intents use their declared
timing rather than inheriting an ordinary wait budget.

**Evidence and calibration.** Research on [task switching and attention
residue](https://www.sciencedirect.com/science/article/pii/S0749597809000399)
supports treating a switch of activity as meaningful. Research on [offloading
delayed intentions](https://pubmed.ncbi.nlm.nih.gov/25404057/) supports offering
a reminder so the person can move on without holding the task in mind.
[Waiting-information studies](https://doi.org/10.1177/002224299606000206)
support adjusting feedback to the nature of the wait. These studies do not
establish universal 10- or 30-minute cutoffs. Validate the defaults across
activities by observing, with consent, when people choose to wait, do
something else, ask for a reminder, or decline when the result arrives. Allow
explicit overrides without needing to infer attention from behavior.

**Nonfiction and practitioner perspectives (informative).**

- David Maister, [*The Psychology of Waiting Lines*](https://liftescalatorlibrary.org/paper_indexing/papers/00000037.pdf),
  distinguishes occupied from unoccupied waits and explains why uncertainty
  changes how a wait feels. Give a credible status and let the person do
  something else; don't keep them in a dialogue while a provider works.
- David Allen's *Getting Things Done* separates the next action from work
  delegated and tracked as [“Waiting For”](https://gettingthingsdone.com/2011/01/waiting-for-advice/).
  Keep an outstanding request discoverable after the immediate interaction
  ends, with its dependency and a next step when it changes.
- Paul Graham, [“Maker’s Schedule, Manager’s Schedule”](https://paulgraham.com/makersschedule.html),
  illustrates how the same wall-clock interval can have different costs in
  different activities. Timing and interruption preferences belong to the
  person and context; one threshold does not fit every activity.
- Don Norman, [*The Design of Everyday Things*](https://jnd.org/books/the-design-of-everyday-things-revised-and-expanded-edition/),
  describes the user's problem of figuring out what happened after an action.
  Report status in terms of the requested outcome and the next decision, not
  just an internal queue or provider state.

### Outcome evidence

Keep outcome, provider progress, and continuation separate:

| Evidence | Outcome or next decision |
|---|---|
| A provider accepted preparatory work | Record acceptance. The requested outcome is still pending. |
| The provider searched and reports no eligible source | Blocked for now. Record search scope and time. Say whether an authorized request remains outstanding; do not promise eventual completion. An empty queue or unreachable provider is not evidence of no source. |
| Work is queued, transferring, or preparing for use | Record the observed stage. If available, record an estimate with its source, observation time, freshness and endpoint (e.g. download completion vs. playable availability). An estimate beyond the latest useful time is a forecast, not a missed deadline. |
| The requested effect has been observed | Record fulfillment with evidence. A resource becoming available is not proof that playback started or another requested effect occurred. |
| Latest useful time passes before fulfillment | Close this occurrence as missed. Record any separately admitted work that remains active. Later availability does not rewrite this outcome or authorize a late effect. |
| Provider rejects, fails permanently, or returns an ambiguous outcome | Close as failed only with evidence of terminal failure. Otherwise retain blocked or indeterminate status; do not invent a cause or automatically repeat a side effect that may already have happened. |
| Caller cancels or a continuation expires | Stop the affected scope; record separately whether an external operation was actually cancelled, remains outstanding, or is unknown. |

The latest useful time is distinct from how long the person will wait for a
reply. A foreground interaction may return a status and end while the intent
is pending. Re-evaluate authority and freshness before dispatching an effect,
especially when a delayed continuation becomes eligible. Notification rules
are defined in [attention](attention.md#progress-blockers-and-final-outcomes).
