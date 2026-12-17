# Draft core: fulfillment declarations

The [declaration](../../schemas/core/fulfillment-declaration-v1.schema.json)
advertises a scoped, versioned contribution for an outcome and a subject.
It links a provider to an exact service-contract operation and names the
kind of evidence the binding can supply. It may restrict the destination.
It does not grant discovery or execution, prove current availability, or
certify that returned evidence meets the request.

An outcome profile defines its subject identity, operation contribution,
applicable constraints and evidence. The first slice uses exact scoped
subject and outcome matching. It distinguishes live view from recording,
playback from acquisition, and fixture measurement from circuit measurement
or rating. Identical payload types do not establish substitutability. A local
deployment may own its outcome vocabulary; unknown required outcomes or
evidence types are ineligible unless explicitly qualified.

Interpret the request before choosing a provider. An explicitly named source
restricts selection; an omitted source allows selection among eligible
offers. Enforce destination and evidence requirements before ranking. A
deployment binds declarations to actual operations and evaluates authority,
freshness and availability under [Fabric assurance](fabric-assurance.md).
After an outcome-unknown side effect, reconcile before replacing the route.
Record provider acceptance separately from observed fulfillment. Use
[attention](attention.md) to present progress and decisions.

This draft describes a single bound contribution. Composition, dynamic
discovery, and qualification of end-to-end live source timestamps require
additional evidence; they are not implied by validating this schema.
An [intent planning service](intent-planning.md) can propose which
contributions to use without owning their execution.

The [discovery vectors](../../../conformance/golden/fulfillment-discovery.json)
check declaration shape independently of deployment eligibility.
