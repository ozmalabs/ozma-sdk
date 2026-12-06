# Resource adoption (draft process)

Adoption establishes a confirmed binding between a particular resource and a
selected mesh. A provider describes what must be true to establish that binding;
the mesh can satisfy those requirements using any authorized resources. A
phone, vendor account, IP address or interactive screen is not a prerequisite
of this profile. A particular provider may genuinely require one of these;
advertise that dependency and its purpose for that path.

## From discovery to confirmed binding

1. **Identify the candidate and destination.** Scope discovery evidence to the
   observer, candidate incarnation and time. Select the destination mesh in
   the caller's namespace. A model name, proximity or an open join window
   alone does not identify which household should adopt a device.
2. **Describe available paths in terms of requirements.** For each path name
   the provider, the prerequisites (such as a compatible radio, proof of
   possession or a credential reference), the operation and its side effects,
   and the evidence that would confirm success. A physical button press and
   an existing ownership credential may be alternatives only if the provider
   accepts either. Never put credential values in a plan or progress report.
3. **Resolve and authorize.** Match requirements to available resources and a
   setup grant covering the candidate, mesh and operations. Proceed automatically
   when one target is established and all requirements are met. Otherwise
   report the exact missing fact, authority or resource and a way to supply it.
   Any suitable interface may present the request, such as “press the switch
   you just installed.” Preserve completed steps while waiting; recheck expiring
   evidence and grants before continuing.
4. **Commission and confirm.** Track one attempt against the selected target.
   After interruption or an uncertain reply, check observed membership and
   identity before retrying. Record partial effects (including a network join)
   separately from adoption. Confirm only when the selected mesh has evidence
   of the binding to that candidate. Repeating adoption of that binding returns
   the existing result. A candidate already owned elsewhere requires an
   authorized transfer path; discovery does not authorize reset or takeover.
5. **Expose the result.** Return the scoped binding or an unresolved requirement
   to the caller. Permission to adopt does not confer permission to actuate,
   assign a room, or publish a service backed by the device.

## Acceptance cases

| Situation | Required outcome |
|---|---|
| A LIFX-style Wi-Fi switch has a supported provisioning path; a mesh provider has the necessary radio, credential reference, target evidence and setup grant. | Provision and confirm without asking the user to install an app or supply the credential again. If the model exposes no supported path, identify the missing provider capability. |
| Two new Zigbee switches are visible; the coordinator is available but the grant covers only the switch just installed. | Request a distinguishing action accepted by the provider. Admit only the identified candidate; bound and close any temporary join window. A join event for the other switch cannot confirm adoption. |
| Connectivity drops after provisioning but before confirmation. | Report an uncertain attempt. On resume, inspect the selected mesh for the candidate before repeating any side effect. |

## SDK boundary

Use `adoptionPathRevision` on the validated v1 path when issuing assessments
and selecting the path. Prior opaque revision labels require reassessment.

Supply a trusted assessment with opaque evidence references, its producing
mesh, candidate incarnation, exact provider path revision and grant reference.
Compare it against the independently selected target and decision time (epoch
milliseconds, validity interval start inclusive and end exclusive). The trust
provider is responsible for grant scope, evidence verification and revocation;
the planner checks binding and freshness without exposing raw evidence.

Publish each alternative as a separate [adoption path](../../schemas/device/adoption-path-v1.schema.json).
Requirement entries are conjunctive references interpreted by the provider;
effects identify changes a setup grant must cover. Confirmation names the
evidence predicate, not a claim that it already holds. Paths contain no secrets.
The TypeScript `assessAdoption` helper takes one path plus fresh assessments
from the trusted caller scoped to the same candidate incarnation, mesh and
provider. Preserve the [trust assessment provenance](../core/security-and-data-lifecycle.md#trust-providers-and-provenance)
behind those inputs: for example, an inventory entry can establish an expected
switch, while a witnessed button press links the candidate to the switch in
front of the installer. The setup grant comes from the mesh authority.
Never treat device-supplied booleans as authorization. `confirmed`
requires observed membership satisfying the declared confirmation predicate.
`reconcile` requires checking the active attempt before issuing another one;
`ready` permits the executor to recheck the grant and claim the attempt once.

These are provider-independent acceptance cases, not claims about supported
hardware models. This process uses the core setup grant and installed binding;
it introduces no commissioning wire format.
