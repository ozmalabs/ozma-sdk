# Draft profile: correlated host hardware

This profile specializes the [reference core](../core/reference.md). System,
chassis, slot, component, controller, sensor and logical storage views reference
the common graph; a host inventory response is a projection. A catalog model
describes a class, not an instance. Reuse an existing scoped graph ID when
evidence establishes identity. A provider record is not a second canonical
device just because it exposes another set of attributes.

## Identity and relationships

- Scope each identity claim by authority and identity kind. Record its value,
  source, applicable resource type, and validity. Distinguish stable logical
  reference, physical asset, incarnation and mutable locators. Device paths,
  PCI addresses, provider URIs, model tuples, and bay numbers alone do not
  establish physical identity. A logical unit and each path to it are not
  separate physical disks; a namespace, virtual volume and physical media are
  not interchangeable.
- Correlate only with qualifying evidence and compatible identity scopes.
  Contradictory or incomplete claims can remain unresolved. Bind correlation
  decisions to their sources, profile and observation window. Do not transfer
  state or authority to a replacement merely because a locator was reused.
- Distinguish containment, slot occupancy, transport attachment, management
  path, observation source, and control authority. Give occupancy and other
  changing relations effective time and provenance. A missing item in a
  partial inventory does not establish removal; keep previous history and mark
  its current coverage. The same sensor may have several reporting providers.

## Readings, coverage and control

A reading identifies subject/incarnation, quantity and observation source,
unit and value when available, sample time and applicability, and availability
or error reason. Retain source units or attributable normalization. A composite
metric is not automatically interchangeable with a reading of an individual
sensor. Distinguish unsupported, absent where established, unavailable, denied,
faulted and stale. A real zero is valid; an unknown has no substitute numeric
value in a normalized projection. Old encodings may retain explicitly
documented compatibility behavior.

A derived group declares typed membership, aggregation, freshness and handling
of missing members, and reports its contributors and coverage. A result based
on a subset must not imply a complete group bound. For example, the maximum
of known readings is not necessarily the maximum of the full group. Consumers
may select different apertures over the same observations. Runtime polling and
cache design are not prescribed.

Read and write capabilities have independent grants and qualification.
Reporting a fan, temperature or BMC does not authorize PWM, power or firmware
operations. A policy that needs a fresh complete group must treat stale or
inaccessible members as a residual and use only a qualified fallback. Actual
control, readback, relinquishment and crash recovery must be qualified for the
provider and operation before claiming those guarantees.

## Conformance

The [hardware vectors](../../../conformance/golden/host-hardware-draft.json)
use synthetic provider reports. The pinned example requires exact scoped
verified identifiers, leaves a locator-only match unresolved, rejects
conflicting matches, distinguishes a replacement in the same bay, and checks
complete versus partial hottest-member queries. Identity proof policies may
vary where the standard leaves them open. The examples neither prescribe a
universal collector nor qualify live hardware.
