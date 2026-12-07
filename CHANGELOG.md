# SDK reference changelog

## 0.1.0-dev.11

- Add draft native service contracts, Contract IR, resource adoption, and
  portable app runtime envelopes. Adoption assessments bind to path content;
  use `adoptionPathRevision` to identify the assessed commissioning path.
- Specify Fabric assurance, scoped storage search, playback handoff and
  generation-safe management of exports and workload migration.
- Document the hybrid QUIC security profile and add a carrier-independent
  mapping bootstrap with framing and selection vectors.
- Tighten Device IR tagged shapes; producers must supply variant-specific
  fields and omit fields belonging to other variants.

Qualification covers schema and contract fixtures, examples, language tests
and generated bindings. Live carrier negotiation, host durability, storage
fencing and provider hardware are outside the qualification of this tag.
Language packages are versioned separately.

## 0.1.0-dev.10

- Establish the versioned reference index, shared graph and intent model, and
  draft infrastructure, routing, transport, network, lighting, hardware, and
  app authoring profiles. Map existing IR and wire boundaries without changing
  their encodings.
- Add a draft widget/app source schema, examples, and independent Python and
  TypeScript package checks. Representation assessments are synthetic; app
  installation, target renderers, and providers are not qualified by this release.
- Exercise deterministic lighting and routing decisions in Python and Node.
  Permission and aperture gates constrain choices independently of preferences.
- Include the existing upstream Device IR write-only SPI correction and
  descriptive firmware provenance work from `75659d3`.

This is an SDK reference prerelease. Existing registry status is preserved;
profile revisions and the new authoring schema remain draft. No new language
package version is published by this tag.
