# Draft profile: local lighting setup and dispatch

This profile exercises the [common model](../core/reference.md) with one
logical lighting group. See the [fixture suite](../../../conformance/suites/core/README.md).

- Select a qualified path to the scoped group and current incarnation. An
  advertised but uninstalled binding may be installed by default setup under
  an applicable setup grant. Only confirmed setup makes it eligible for use.
  The invocation grant does not permit installation or wider actuation.
- On invocation, select only an installed, reachable path authorized for the
  current target. A pinned policy may prefer direct, mediated or relay
  control. Delivery failure before an effect permits reevaluation under that
  policy; an uncertain toggle must not cause a blind second toggle.
- Report independently of dispatch. A provider acknowledgement is not an
  effect observation. Retain delayed, duplicate and missing observations at
  their corresponding aperture; do not trigger a second action from a report.
- If a binding refers to an old incarnation, reject rather than addressing
  a new target by name. Preserve the logical intent for later resolution.

The fixture uses discrete provider outcomes, virtual time and fixed IDs. It
does not claim transport interoperability, physical latency, or exactly-once
device effects under arbitrary providers.
