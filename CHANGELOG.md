# SDK reference changelog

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
