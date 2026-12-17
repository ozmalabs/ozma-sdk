# Make the combination new, not the integration

Research note · 2026-12-17 · [SDK design rule](../spec/prose/core/reference.md#composition-without-pairwise-integration)

**A new participant should describe what it offers or needs once. Its arrival
should expand what existing participants can do without requiring their authors
to anticipate it.** This is a principle for designing computing systems, from
device drivers to user interfaces. Its unit of reuse is a meaningful capability,
not a connection between two named products.

There is substantial precedent for the arithmetic, independent extension,
and even first encounters without customization. The Ozma research question
is whether one discipline can preserve that property *across* domains,
including changes in representation, physical consequences and authority.
This is a literature comparison and proposed test, not a priority claim or a
report that the SDK already passes it.

## Three results that are easy to conflate

1. **Factorization.** With N source formats and M targets, a fixed adequate
   intermediate representation permits N imports and M exports instead of NM
   directed translations. This counts independently maintained translations,
   not lines of code, execution time, possible interactions or tests.
2. **Independent extension.** A producer and consumer developed after the core
   was frozen can use one another through existing roles. They share a contract,
   not knowledge of one another. A central registry containing every pair fails.
3. **Adequacy.** The combination preserves the work for the intended recipient.
   A connection, parsed message, visually convincing substitute or successful
   API call alone cannot establish this. Qualify a named operation under named
   conditions, not an entire product pair.

## Closest precedents

| Work | What was factored out | Where to look for remaining coupling |
|---|---|---|
| Hohpe & Woolf, [Canonical Data Model](https://www.enterpriseintegrationpatterns.com/patterns/messaging/CanonicalDataModel.html) | The exact translator-count argument. Six bidirectional applications need 30 direct translators or 12 to/from a common model. For two applications the common model costs more. | A common envelope can still carry private meanings requiring every recipient to learn every sender. Count transformations inside the broker too. |
| Edwards et al., [Speakeasy: recombinant computing](https://faculty.cc.gatech.edu/~keith/pubs/mobicom2002-speakeasy.pdf), MobiCom 2002 | Explicitly sought *serendipitous interoperability* using fixed domain-independent interfaces, mobile code and user judgement. This is the closest statement of the first-encounter ambition. | Code supplied once by an endpoint can be reusable. Code that must know both partners remains pair work. Choosing what to connect is different from teaching it how. |
| W3C, [WoT Architecture 1.1](https://www.w3.org/TR/wot-architecture11/), [Thing Description 1.1](https://www.w3.org/TR/wot-thing-description11/) and [Profiles, November 2025 working draft](https://www.w3.org/TR/2025/WD-wot-profile-20251104/) | The draft defines out-of-the-box interoperability for any consumer and thing conforming to the same profile, without additional customization. Descriptions expose properties, events, actions and protocol forms. | A shared profile constrains real choices. Check whether its guarantees cover the requested meaning, timing, security and domain. A different profile per pair just renames the matrix. |
| [ISO/IEC 24752 Universal Remote Console overview](https://openurc.org/overview/), Nichols et al., [Personal Universal Controller](https://kilthub.cmu.edu/articles/journal_contribution/Generating_Remote_Control_Interfaces_for_Complex_Appliances/6605954) and [Huddle](https://wolfcry.net/assets/papers/2006-Huddle-Automatically-Generating-Interfaces-for-Systems-of-Multiple-Connected-Appliances.pdf) | Abstract device interaction descriptions support alternative interfaces. Huddle goes beyond a single appliance to content flows, task planning and aggregate controls. | A generated form may expose all operations while losing the user's task. Try “watch this here” across a source, switch, display and speakers rather than four sets of remote buttons. |
| [OWL-S](https://www.w3.org/Submission/OWL-S/) and [WSMO](https://www.w3.org/Submission/WSMO/), W3C member submissions | Services can publish capabilities, preconditions and effects. Goals can be independent of services. WSMO explicitly models mediation. | Inspect each mediator: conversion between shared units is reusable; a table of private service conventions is integration debt. A declared effect is not an observed effect. |

## The principle at other layers

| Source | Design lesson for Ozma |
|---|---|
| Codd, [A Relational Model of Data for Large Shared Data Banks](https://www.seas.upenn.edu/~zives/03f/cis550/codd.pdf), 1970 | Data independence protects applications from storage arrangements. Change the provider's internal structure while preserving logical identity and query meaning. |
| Pike et al., [Plan 9 from Bell Labs](https://9p.io/sys/doc/9.html) | Processes, graphics and network resources can participate in file-like namespaces. Uniform access is powerful; an application still needs to understand the contents of a control file. |
| Lattner, [The Architecture of LLVM](https://aosabook.org/en/v1/llvm.html) and [LLVM IR data layout](https://llvm.org/docs/LangRef.html#data-layout) | Separate front ends from back ends. The IR must retain consequential target assumptions. An IR is not a promise that every artifact is portable unchanged. |
| Fielding, [REST §5.1.5](https://www.ics.uci.edu/~fielding/pubs/dissertation/rest_arch_style.htm#sec_5_1_5) and W3C [Web Architecture §5](https://www.w3.org/TR/webarch/) | Uniform interfaces and orthogonal specifications allow independent evolution. Fielding explicitly identifies the cost of transferring standardized rather than application-specific forms. Keep optimized paths behind the same obligations. |
| [GStreamer negotiation](https://gstreamer.freedesktop.org/documentation/additional/design/negotiation.html) and [ROS 2 QoS compatibility](https://docs.ros.org/en/jazzy/Concepts/Intermediate/About-Quality-of-Service-Settings.html) | Downstream suggests and upstream selects media formats; ROS compares requested and offered guarantees. Compatibility is directional. An observer accepting best effort and a recorder requiring reliability may get different answers from one source. |
| [MCP introduction](https://modelcontextprotocol.io/docs/getting-started/intro) and [tool contract](https://modelcontextprotocol.io/specification/2025-06-18/server/tools) | Standardize discovery and invocation of tools across hosts. A tool description does not establish substitutability, trust or authorization. A model repeatedly rediscovering private conventions pays for integration at runtime. |

## What the theory implies

**How much belongs in the common layer?** [RFC 3439](https://www.rfc-editor.org/rfc/rfc3439.txt)
describes the Internet hourglass. Micah Beck's [On the Hourglass Model](https://web.eecs.utk.edu/~mbeck/OnTheHourglassModel.pdf)
formalizes the trade-off: weakening a specification admits more possible
supports but can lose applications. Start with the work that must be possible;
seek the weakest sufficient shared guarantees. Weakness is logical, not a count
of fields. Do not require a lamp to implement a scene graph, or reduce all
actions to opaque bytes. Use a small common basis and independently reusable
contracts for time, geometry, interaction, effects and other concerns.

**Can both sides evolve?** Zenger & Odersky's [independently extensible
expression problem](https://homepages.inf.ed.ac.uk/wadler/fool/program/final/10/10_Paper.pdf)
asks how to combine independently developed extensions to data and operations.
This is a useful analogue, not a proof of automatic semantics. If a genuinely
new operation requires a different rule for every genuinely new kind of data,
modular packaging alone cannot supply those rules. Look for shared structure
on which the operation can be defined once. Otherwise expose the missing role.

**What makes substitution sound?** [Liskov & Wing](https://www.cs.cmu.edu/~wing/publications/LiskovWing94.pdf)
address behavioural subtyping. [Garlan, Allen & Ockerbloom](https://ics.uci.edu/~taylor/ICS221/papers/ArchMismatch.pdf)
show how hidden assumptions defeat reuse. Compare preconditions, effects,
history, ownership, event ordering and recovery, not just signatures. Two
operations named `stop` may mean pause, cancel or destroy. A common button is
no reason to substitute one for another.

**How would we know it worked?** [Saltzer, Reed & Clark](https://web.mit.edu/Saltzer/www/publications/endtoend/endtoend.pdf)
locate some correctness checks at the application endpoints. [Goldreich, Juba
& Sudan](https://people.csail.mit.edu/madhu/papers/2009/gjs-full.pdf) study
goal-oriented communication and conditions under which sensing progress helps
overcome lack of prior understanding. Their formal setting does not license
guessing physical effects. For Ozma, verify what the receiver could actually
do or perceive. A successful request to route audio can coexist with silence.

## Detect a hidden matrix

For a fixed operation and context, let `P[i,k]` mean producer i offers complete
role k and `C[k,j]` mean consumer j accepts it. In the simple case where any
one such role suffices, compatibility is the Boolean product
`B[i,j] = OR_k (P[i,k] AND C[k,j])`. Each reusable role covers a rectangle
of combinations. See Miettinen & Neumann, [Boolean matrix factorization](https://ijcai.org/proceedings/2020/0685.pdf).
This is a diagnostic model, not a runtime algorithm or a licence to approximate
authorization. Real routes may require conjunctions, constraints and shared
resource admission.

One role per successful pair reproduces any matrix exactly and saves nothing.
Even one role per producer can hide an entire row of private exceptions in
each consumer. Count the total descriptions and maintenance work, not just the
number of role names. Conversely a sparse result is not evidence of poor design:
one unit rule can reject many combinations correctly. The question is whether
the rule generalizes to a participant its author has never encountered.

A binding computed at runtime may name both ends. A user may select a particular
screen, consent to a particular action or prefer blue fish. Those are ordinary
choices. The defect is needing new knowledge **of how those two implementations
work together** before a compatible choice can work. Separate that cost from
the cost of art, routing, policy, discovery and integration testing.

## The time dimension: pay for a change, not every use

Eliminating pair adapters still permits a perfectly generic system to repeat
the same expensive conversation forever. Compare `K` uses with `D` relevant
changes. Aim to make discovery and selection track unresolved changes rather
than uses. There can be **zero** preliminary support requests even on first
use. This is not an O(D) claim about media delivery, authentication, concurrent
admission or the cost of detecting change.

Three different ways to save work:

* **Avoid the question.** A good default with cheap, side-effect-free rejection
  lets the first useful request also test the assumption. A remembered setting
  can improve the choice. HTTP [If-Match](https://www.rfc-editor.org/rfc/rfc9110#section-13.1.1)
  illustrates checking a precondition at the owner in the request itself.
* **Reuse the answer.** Keep the last effective choice at the appropriate
  scope, or derive it from evidence already carried by normal traffic. Cache
  only what costs less to retain than to recover. A historical success supplies
  a candidate, not an assertion about a new resource incarnation.
* **Preserve the result.** Keep a useful existing route when feasible. Compare
  its idle bandwidth, energy, privacy and lease costs with reopening. A stopped
  route can still leave a useful remembered preference.

**RTSP comparison.** Instrument an actual cold and repeated player trace.
`OPTIONS → DESCRIBE → SETUP → PLAY` is a possible trace, not a mandatory four
round trips. [RTSP 2.0 §13](https://www.rfc-editor.org/rfc/rfc7826#section-13)
separates method discovery, presentation description, transport/session setup
and playback. A client may already have a description; SETUP can offer transport
alternatives. [Pipelining](https://www.rfc-editor.org/rfc/rfc7826#section-18.33)
can overlap requests. Overlapping work, eliminating it and retaining the session
are different savings. A new upstream RTSP session still needs its protocol
setup even when Ozma already knows a working selection. Charge that work to
the route. Avoiding a probe does not require replayable transport early data;
see [TLS 1.3 §8](https://www.rfc-editor.org/rfc/rfc8446#section-8).

**Replay test:** run the same request cold, after teardown, while active,
after an unrelated edit, after an incompatible change and after a lost reply.
Include a costly or irreversible operation where a preliminary check is justified.
Count support-only probes, full plan searches, setup operations, serial round
trips, bytes and time to first usable receiver output on both sides of the
bridge. Record idle costs and failed attempts too. Require zero support-only
probes on the safe default and applicable warm paths, zero restarts for an
already satisfied continuing intent, bounded recovery and no duplicate effects.
Report mandatory legacy work separately. These are proposed gates, not measured
RTSP performance or claims about the current Ozma runtime.

## First falsifiable experiment

1. Publish the role contract, supported outcomes and rejection cases before
   selecting participants. Freeze the resolver, vocabulary and default policy.
   Do not let “compatible” mean “whatever happened to pass.”
2. Build two sources (processes, build jobs) and two views (table, arena) from
   the contract in isolation. Hold back one combination. Both sources offer
   inspectable members, activity, lifecycle and named actions. The arena can
   realize these roles without knowing either operating system or build tool.
3. Run the held-back combination, then introduce a previously unknown producer
   and consumer. Change labels, ordering and provider implementations without
   changing the contract. Check semantic outcomes and accessible alternatives,
   not pixel identity. Remove an obligation in a negative control: inspection
   can remain available while an unsupported action is absent or refused.
4. Check that no one edited the resolver, prompts, profiles, adapter data or
   the opposite endpoint. Audit runtime requests for hidden translation work.
   Check the operation at its owner, including stale identity and lost replies.
5. Repeat outside UI with a source, converter and two sinks. A shared resource
   limit can prohibit simultaneous use even when each route works alone.
   Distinguish incompatibility from temporary unavailability and denied access.

Record new pair-specific rules (target **zero**), endpoint work, shared
contract changes, human intervention, runtime cost, unsupported obligations,
wrong acceptances and wrong refusals. Separately report the cost of qualifying
combinations. A single held-out success is evidence for that slice, not a
general scaling proof. A new reusable capability is progress, but if it was
needed after the freeze, the original first-encounter trial failed.

The [workshop renderer](../examples/workshop/world.js) knows Pip, Rue and task
state. It demonstrates continuity, **not** independent composition. The
[workspace plan](world-workspace-plan.md) tracks the first UI experiment.
The [Graphic Equalisation review](world-workspace-ge-review.md) explains why
the cheapest common representation can still fail the recipient.
