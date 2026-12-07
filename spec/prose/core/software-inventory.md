# Software inventory — draft 1

A software inventory reports what is installed on one host and which
ecosystem owns it. The [inventory schema](../../schemas/core/software-inventory-v1.schema.json)
is the body a host sends in one report. Field names match the runtime wire
format, so an existing producer's output validates unchanged.

## Snapshot

A snapshot has `records`, `reported_at` (Unix seconds, may be fractional) and
optionally `sources`. A snapshot replaces the host's previous one. A consumer
must not merge two snapshots or treat a title missing from a snapshot as
uninstalled unless that snapshot's `sources` show the owning source was
observed. A failed source is reported as `observed: false`, not omitted.

## Records

Each record identifies one installed or provisioned title by `source` and
`source_id`:

| `source` | `source_id` | `version` |
|---|---|---|
| `steam` | AppID | `buildid` |
| `microsoft_store` | PackageFamilyName | package version |
| `winget` | winget package ID | installed version |
| `dpkg`, `rpm`, `snap`, `brew` | package name | package version |

Other sources use a lower-case token and their own native identifier.
`source_id` may be empty only when the source has no identifier. A consumer
then falls back to `(source, name)`, and that identity is weaker.

- `scope`: `system`, `user`, `provisioned` (staged for future users, not
  installed for a current user) or `unknown`.
- `managed_by`: which party owns updates, for example `steam`, `winget`,
  `mdm` or `ozma`.
- `update_state`: `current`, `outdated`, `external_managed` (the vendor
  owns updates; Ozma reports but does not patch), `unknown` or
  `unsupported`. A consumer must not report an `external_managed` title as
  unpatched without saying who manages it.
- `identifiers`: namespaced string identifiers such as `steam_appid`,
  `package_family_name`, `purl` or `cpe`.
- `metadata`: source-native fields, kept verbatim, for example Steam
  `StateFlags` or MSIX `is_framework`.

Empty strings mean "not reported". They are distinct from a missing record.

## Sources and operations

`sources` lists what each source can do: `discover`, `inventory`, `latest`,
`install`, `update`, `remove` and `launch`. A source marked `external_only`
cannot list `install`, `update` or `remove`. Steam and Microsoft Store are
`external_only` by default, so Ozma may launch their titles but must not edit
their files or force updates. Listing an operation is a capability, not a
grant. Admission goes through [Control](control.md).

## Relation to the service catalog

An installed title is a `ready` offer for its service in the service
catalog. A store listing that is not installed is `activatable`, with the
store's download, install and purchase steps. A title from an
`external_only` source can only become ready through that source's own
client. That is a step `satisfiedBy: external`, not an Ozma install.

## Round trip

The `software-inventory/1` profile in the
[round-trip suite](../../../conformance/roundtrip/README.md) requires
byte-exact recovery of a snapshot, including unknown `metadata`. It also
requires refusal of an unrecognised `scope`, rather than coercing it to
`unknown`.

## Runtime mapping (informative)

Inspected runtime revision `edf87ce5eb61bd1cc0a02d857a3b58c607d89812`.

| Producer → consumer | Mapping and limits |
|---|---|
| `ozma-node/src/software/` (`steam.rs`, `microsoft_store.rs`, `native.rs`) → `report.rs` | Exact for `{records, reported_at}` and every record field except `user_sid`. `SoftwareRecord` has no `user_sid`, so the node ignores it on input and never emits it; it is a controller field. The node does not send `sources` yet, so consumers cannot tell a failed source from an empty one. |
| Controller `POST /api/v1/software/hosts/{host_id}/inventory` | Partial. The controller accepts the same body but rewrites it on ingest. Scope and update-state aliases are coerced, unknown values become `unknown`, and unknown top-level fields move into `metadata`. A controller export therefore does not round-trip the producer's bytes. A conforming consumer refuses unknown values instead. |
| `docs/software-source-management-plan.md` §4 adapter contract | Partial. `capabilities()` maps to `sources[].operations` and `external_only`. Mutation operations are not wired in the runtime. |

No live Steam, Microsoft Store or package-manager provider is qualified by
this draft.
