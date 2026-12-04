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
