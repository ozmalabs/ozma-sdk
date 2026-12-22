# Delivery UI design review

## One application UI across hosts

Define an interaction once. A host may supply reusable controls, input, window
management and platform integration. Keep application names, task wiring, menus,
validation and layout out of host adapters. A new host should need no changes
when a new application uses supported capabilities. Review both surfaces with
the same package and fixtures before declaring a feature portable.

`delivery.bundle` now includes Application IR and InterfaceIntent companions for
the ten roles in `delivery_intent.py`. The application revision identifies the
base manifest, while the package pin and manifest revision cover the complete
records. Admission checks the exact supported profile. The shared renderer maps
semantic content roles to editors and checks the service read/save bindings.
The service controls authorization. Administration declares overview only.
The other nine declare state read and save. Older packages remain supported.

### Author a document application

For an independent collection, declare a stable application ID, title and one
content role. See [two examples](../examples/delivery/documents.json) and the
[source schema](../spec/schemas/display/delivery-document-v1.schema.json).

```json
{"schema":"org.ozma.document/1","id":"field-journal","title":"Field Journal","role":"rich-text"}
```

Supported roles: `rich-text`, `spreadsheet`, `presentation`, `vector-canvas`.
Optional `save` replaces the complete default policy. The compiler checks the
timing relationships, emits revision-bound tasks and controls, and rejects
unsupported roles or extra fields. No source field grants access. The owner
checks the principal, application ID, document capability, package pin, revision
and state version. Selection is local. Each application has separate storage.

From the SDK root, with `ROOT` set to an initialized test host:

```sh
export PYTHONPATH=python
python3 -m ozma_sdk.delivery bundle documents.ozro examples/delivery/documents.json
# Verify the returned pin and set PIN before admission.
python3 -m ozma_sdk.delivery admit "$ROOT" documents.ozro --pin "$PIN" \
  --app field-journal --app briefs --user alice --capability document
```

Both examples use the same rich-text controls. This profile does not admit
privileged routes, multiple surfaces or custom code. The independent GTK host
supports collection operations; content editing in the desktop shell uses WebKit.

### Compose several document surfaces

The [Project Workspace example](../examples/delivery/project.json) uses the
[workspace source schema](../spec/schemas/display/delivery-workspace-v1.schema.json).
Declare 2–12 ordered surfaces. Each surface has its own ID, title, supported
document role and optional save policy. The compiler binds a local selection
task to the parent and creates a pinned document manifest per surface. The
storage identity depends on the parent and surface IDs. Keep those IDs stable
across renames and reordering. Do not reuse one for incompatible data.

```sh
python3 -m ozma_sdk.delivery bundle project.ozro examples/delivery/project.json
# Verify the package and set PIN to its pin. Both capabilities are required.
python3 -m ozma_sdk.delivery admit "$ROOT" project.ozro --pin "$PIN" \
  --app project --user alice --capability workspace --capability document
python3 -m ozma_sdk.delivery revoke "$ROOT" --app project --surface budget --user alice
```

`/plan?app=project` selects the first allowed surface. Add `&surface=budget`
to request a particular one. Plans contain only authorized choices. Switching
flushes outstanding edits before loading the next surface. Selection alone
does not write data. All surfaces are granted at initial admission. Revoking
the parent removes the user's grants to all its surfaces. Existing private
copies on a device remain readable offline. Switching to another surface
requires connectivity. The native GTK selector emits the same stable choice
IDs; the full desktop workspace still uses WebKit.

### Resolve workspace measurements

Set `"dataContract":"org.ozma.data.workspace/1"` on a workspace to use the
[local measurement contract](../python/ozma_sdk/contracts/workspace-data-v1.json).
Each entry maps a requested measure to eligible source roles, an integer result
and a trusted counting operation. For example, Project Workspace asks for the
number of objects saved across its Design documents:

```json
{"id":"objects","label":"Design objects","source":"design",
 "measure":"object-count","type":"integer","access":"read","targets":["briefing"]}
```

The count includes hidden objects. A malformed object list makes the count
unavailable. Applications cannot supply a field path, executable operation or
provider URL. The compiler checks source roles and pins the contract bytes in
the workspace revision. Admission repeats that check. Both hosts reject a
different contract revision with HTTP 409 before returning readings. Keep
published contract files immutable; introduce a new version for changes.
Existing workspaces without `dataContract` retain their original measurements.
This local profile covers committed document collections only. It does not
implement external OzmaDS provider discovery or substitution.

### Choose how the host supplies counts

Project Workspace opts into two local providers in preference order:

```json
{
  "dataContract": "org.ozma.data.workspace/1",
  "countPolicy": {
    "providers": ["summary", "collection"],
    "freshness": "current",
    "maxCollectionBytes": 1048576
  }
}
```

These fields go alongside `bindings` and `surfaces`. The compiler requires
at least one integer measure. List each of `summary`, `worker`, `collection`
at most once in preference order. Both hosts check availability inside the
authorized read transaction. Only current results qualify. `maxCollectionBytes`
limits the size of each source's UTF-8 JSON eligible for direct count evaluation
(0–1048576 bytes). It does not limit separate literal reads, background work
or SQLite page traffic. If no provider qualifies, `provider` is `unavailable`
and the result is null. A qualifying provider with malformed data also returns
null. Omitting the policy preserves direct computation. The earlier
`countProviders: ["summary", "collection"]` shorthand remains valid alone.

When `summary` is listed, admission registers the requested measures for each source.
On each successful source save, Python and Rust compute those measures from
the validated document collection and store one row per principal, source and
measure in the same SQLite transaction as state, the ledger point and queue
message. This adds work on save and avoids loading the document JSON for
subsequent count reads. The summary contains a count or null and identity
metadata. It does not contain document names or content.

After checking grants, the resolver accepts a summary only for the current
principal, source, measure, package pin, data contract revision, state version
and latest scoped OzmaDelta point. A missing or stale summary selects the
next permitted provider. With the example policy existing collections work immediately and
acquire summaries on their next save. Reads do not populate summaries.
An unavailable count remains null. Revocation blocks access through either
provider. With this option enabled, integer readings report `provider` as
the selected provider. The cursor tracks source changes and worker publication.
Literal spreadsheet readings always come from the collection.

### Offload a count to a local process

For example, set `providers` to `["worker", "collection"]` and
`maxCollectionBytes` to `0` in a test copy of Project Workspace before bundling
and admission. Save a Briefing deck. From the trusted host account, run:

```sh
PYTHONPATH=python python3 -m ozma_sdk.workspace_worker "$ROOT" \
  --user alice --workspace project --binding-id slides
```

The one-shot process verifies the package binding and source grants, computes
the measure outside the write transaction, then rechecks authority, version
and ledger point before publication. It needs local host database access.
Neither an executable nor a URL is accepted from a package. Subsequent saves
invalidate the result; rerun the command to publish the new count. The shipped
example uses no worker and requires no scheduler.

### Read one binding from an independent host

`WorkspacePeer` reads from an independent database. By default it requires the
same admitted OzmaPack pin. An operator selects the remote origin and supplies
a credential outside the package. Prefer a scoped token. The older password
option retains the account's normal permissions. Only use trusted origins.
HTTPS certificate checks
are enabled; plain HTTP is limited to numeric loopback addresses for tests.
Redirects are not followed. This does not alter an application's local state.

```python
from ozma_sdk.workspace_peer import WorkspacePeer

peer = WorkspacePeer(root, origin, principal, None, 'project', 'overview', 'slides',
                     token=secret_path.read_text().strip())
try:
    current = peer.refresh()
    if peer.watch:
        current = peer.refresh(wait=True)  # one bounded conditional read
finally:
    peer.close()
```

`root` is a local host directory (`Path`). The remote source is authoritative
for this read. Both hosts must grant the principal the workspace, source and
target. `view=offers` returns [authorized metadata](../spec/schemas/display/workspace-offers-v1.schema.json)
without values. The client checks the exact offer and target revision before
requesting `view=readings&binding=slides`. The response budget defaults to
8192 bytes per JSON body, capped at 65536. The cursor includes the binding ID.
Only an unchanged response reuses the in-memory reading. Failure, denial or
close clears the client's reading and cursor. After interruption call `refresh`
again for a fresh snapshot. Callers must clear their own displayed copies on
failure. No credential, cursor or remote value is written to local state.
Python owners offer immediate reads; Rust owners can also hold a request until
a change or timeout. Callers schedule further reads; this API does not launch
a background loop or automatically replace a local UI binding.

### Route a workspace reading to another owner

The Python and native Rust delivery hosts accept the same operator-owned
[routes file](../spec/schemas/display/workspace-routes-v1.schema.json). Without
a `provider` mapping both hosts must admit the same workspace package. Issue a delegated credential for
each binding on its owner as described below. Put each token in a private
regular file outside the application package. Example `routes.json` (replace
the pins and origins):

```json
{
  "schema":"org.ozma.workspace-routes/1",
  "routes":[{
    "principal":"alice", "workspace":"project", "surface":"overview",
    "binding":"slides", "pin":"REPLACE_WITH_ADMITTED_PIN",
    "origin":"https://briefing.example.org", "tokenFile":"slides.token",
    "maxBytes":8192
  },{
    "principal":"alice", "workspace":"project", "surface":"overview",
    "binding":"budget-total", "pin":"REPLACE_WITH_ADMITTED_PIN",
    "origin":"https://finance.example.org", "tokenFile":"budget.token",
    "maxBytes":8192
  }]
}
```

```sh
PYTHONPATH=python python3 -m ozma_sdk.delivery serve "$ROOT" --workspace-routes routes.json
# Or use the native executable with an initialized host:
ozma-delivery "$ROOT" 8080 --workspace-routes routes.json
```

Paths are relative to the configuration file. Restart after rotating credentials.
Keep configuration and its directory under operator control. The client still
uses its existing workspace plan and refresh intent. The linked value is marked
**Remote**. Editing the local Briefing deck does not modify the remote deck.
Other principals and unconfigured bindings continue to read local state.
If a remote request fails or the token expires, the display shows Unavailable
on the next check. It never substitutes a local value. If local access is
withdrawn, the binding is omitted. A delegated request cannot forward the
remote reading to another host. Local grants are rechecked after network I/O.

The host permits up to 64 routes and two remote bindings per principal,
workspace and target surface. It rejects duplicate binding IDs within that
group. The two lookups run concurrently with a host-wide limit of two outbound
lookups. Each has its own authorization, response limit and cursor. Readings
follow package order regardless of route order. A scoped read requests only
its binding. If one owner fails, other readings remain independently usable.
The combined cursor can return HTTP 204 only when every requested remote
lookup succeeds and nothing changed. Python uses a
two-second socket timeout. Rust uses a 1.5-second deadline per outbound request,
disables proxies and redirects, and verifies HTTPS using rustls and WebPKI
roots. The first lookup requests an offer followed by a scoped reading.
Both clients enforce the configured per-response byte limit. The host
keeps a transient reading and cursor in memory for conditional refresh. The
origin and token stay on the server. Either host can supply or consume a
reading without a Python sidecar on the native host. For a routed target the
native consumer returns immediate conditional responses instead of waiting
on local-only change notifications. Remote changes are checked at the
target's refresh interval. There is no background replication or write-back.

### Map a count from another package

For example, [Presentation Studio](../examples/delivery/studio.json) publishes
`published-slides` on `review`. Project Workspace calls the same measurement
`slides` on `overview`. To connect them, admit Studio on the owner and issue
its credential using `--workspace studio --surface review --binding published-slides`.
Transfer that token privately. Obtain the Studio package and its trusted pin
separately. On the consumer, verify and stage the package before starting delivery:

```sh
PYTHONPATH=python python3 -m ozma_sdk.delivery stage-provider "$ROOT" studio.ozro \
  --pin "$STUDIO_PIN" --workspace studio
```

Staging stores the verified image under its pin without creating applications,
grants or document state. Keep Project's pin on the outer route. Set the origin
and token file to Studio's and add this `provider` object to the `slides` route,
substituting the real Studio pin:

```json
{"provider":{"workspace":"studio","surface":"review",
             "binding":"published-slides","pin":"REPLACE_WITH_STUDIO_PIN"}}
```

Both hosts require a read-only integer count with matching data contract
revision, measure and source document role. The operator chooses which
collection is relevant. Matching spreadsheet coordinates alone cannot establish
that two cells mean the same thing, so literal cells require the original package.
The peer checks the owner's pin, target revision, principal and scoped offer.
The consumer presents the local label and binding and marks the value as remote.
After a provider package change, stage the new image, update the pin and
credential, and restart the consumer.

### Share an approved budget

[Finance](../examples/delivery/finance.json) publishes its primary ledger's B2
as `allocation`. [Funded Project](../examples/delivery/funded-project.json)
uses A1 for its local `budget-total`. The two packages independently declare
the same `type: money` and `measure`:

```json
{
  "schema":"org.ozma.approved-budget/1", "currency":"AUD", "scale":2,
  "scope":"project-17", "period":"2026-Q4", "freshness":"current"
}
```

The owner designates the cell as the approved allocation. The SDK checks the
declaration and amount; approval workflows and audit evidence remain the
owner's responsibility. `current` means the latest committed document version
at lookup time. It does not impose a maximum age on the underlying budget.
The reporting period is a calendar quarter. Agree on a case-sensitive scope ID
and three uppercase currency letters in advance. The SDK checks the code's
syntax and exact equality, without consulting a currency registry.

Use the staging instructions above with `--workspace finance`. Issue the
owner token for `--workspace finance --surface report --binding allocation`.
On Funded Project's `budget-total` route, use the Funded Project pin, the
Finance origin and token file, and set `provider` to:

```json
{"workspace":"finance","surface":"report","binding":"allocation","pin":"REPLACE_WITH_FINANCE_PIN"}
```

Both hosts require all six measure fields to match. Cell coordinates stay
local to each application. Store a nonnegative decimal string with 1–18
whole digits, no redundant leading zeroes and exactly `scale` fractional digits
(0–4; omit the decimal point at zero scale). For example, `7300.50` displays
as `AUD 7300.50 · 2026-Q4`. Values remain strings throughout delivery, without
floating-point conversion, rounding or currency conversion. Missing cells,
formulas, malformed amounts and revoked access yield an unavailable reading.
`0.00` is a valid amount at scale 2.

### Define a decimal quantity

[Operations](../examples/delivery/operations.json) shows the local stock count
alongside a temperature supplied by [Cold Store](../examples/delivery/cold-store.json).
Both packages use the [OzmaDS quantity profile](../spec/prose/profiles/ozmads.md#committed-decimal-quantities).
Declare a `quantity` binding on a primary spreadsheet document with `access: read`
and the following `measure`:

```json
{
  "schema":"org.ozma.data.quantity/1", "quantity":"example.air-temperature/1",
  "unit":"Cel", "scope":"warehouse-7.freezer-3", "precision":5, "scale":2,
  "signed":true, "freshness":{"maxAgeMs":30000,"quality":"good"},
  "provenance":"committed-cell"
}
```

Stage Cold Store on the Operations host with `--workspace cold-store`. Issue
the owner token for `--workspace cold-store --surface report --binding air`.
Map `operations/overview` binding `temperature` to the following provider:

```json
{"workspace":"cold-store","surface":"report","binding":"air","pin":"REPLACE_WITH_COLD_STORE_PIN"}
```

Enter `125` in Operations' Inventory B1. Cold Store's binding specifies
`column: 2`, `timestampColumn: 3` and `qualityColumn: 4` on row 2. Enter
`-18.50` in Log B2, the observation time as Unix milliseconds in C2 and
`good` in D2. For a demonstration, obtain a current timestamp with
`python3 -c 'import time; print(time.time_ns() // 1000000)'`. Commit the row
and open Overview within 30 seconds of that timestamp. Overview displays
`-18.50 Cel` and `125 cases`. Only the temperature is remote.
A different unit, scope, age limit or required quality prevents the mapping.
With no route, the local temperature comes from Inventory A1. A configured
route that fails clears the temperature without reading A1 as a substitute.

### Expiry and recovery

The value, timestamp and quality must occupy three distinct columns of the
same row. Only the selected measurement and its sample metadata are shared.
`maxAgeMs` accepts 1,000–86,400,000 milliseconds. `quality` requires an exact
match to `good` or `verified`, as asserted by the publisher. Neither label
proves calibration or device identity. Keep host and display clocks synchronized.

The owner and consumer check age independently. An expired, future-dated,
malformed or wrong-quality sample displays as unavailable. The browser, WebKit
and independent GTK label use the absolute expiry time, so refreshing the
same version cannot extend the deadline. Timers run when the UI event loop
can process them. The browser and WebKit fetch new samples at the declared
visible refresh interval. A standalone GTK label needs a new plan to show a
replacement. The deadline can precede the next refresh; choose an interval
shorter than the sample lifetime to reduce gaps. Saving unrelated data does
not renew a sample. Quantities using `freshness: "current"` keep the original
committed-value behavior and omit both metadata columns.

For another quantity, agree on the versioned meaning, unit, scope and decimal
rules, then change the package declarations. For example, `example.meter-total/1`
with unit `kW.h`, precision 38, scale 6 and `signed: false` uses the same controls.

### Publish directly to native observation storage

[Published Operations](../examples/delivery/published-operations.json) contains
two alternative workspace definitions for the example above. Use fresh roots
since the examples share application IDs. The paired check packages each
definition separately. For a single owner you can also bundle the file as-is
and admit `cold-store` for Alice with workspace and document capabilities.
The `log` surface supplies the source permission. Its document contents are
never consulted for the published value. The report still has read-only access.

On the **owner**, issue a dedicated publisher credential:

```sh
PYTHONPATH=python python3 -m ozma_sdk.workspace_access issue "$ROOT" \
  --principal alice --workspace cold-store --surface report --binding air \
  --publish --ttl 900 --output "$PRIVATE_DIR/probe.token"
```

Save the printed revocation handle and securely transfer the private token
file to the publishing worker. The operator provisions the SQLite table on
first issuance. Both delivery hosts can ingest observations. This example
uses a simulated sample and the loopback owner on port 8080:

```sh
python3 - "$PRIVATE_DIR/probe.token" <<'PY'
import http.client, json, pathlib, sys, time
token = pathlib.Path(sys.argv[1]).read_text().strip()
sample = dict(publisher='freezer-3-probe', observedAtMs=time.time_ns() // 1_000_000,
              quality='good', value='-18.50')
conn = http.client.HTTPConnection('127.0.0.1', 8080, timeout=5)
conn.request('POST', '/observations', json.dumps(sample), {
    'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
    'X-Ozma-Action': '1'})
response = conn.getresponse()
print(response.status, response.read())
conn.close()
PY
```

Use verified HTTPS off-host. Send the original observation timestamp. The
request body is limited to 1024 bytes. Success returns HTTP 200 and the new
version. Malformed or stale samples return 400, invalid publisher grants 403,
and repeated or older otherwise-valid timestamps 409. A rejected publication
leaves the previous sample unchanged. Each accepted write replaces one row
per principal, workspace, binding and package pin. Expired values are hidden;
the last sample remains stored, including its timestamp for replay checks.
`retention: "latest"` keeps no history. Retired package rows require explicit cleanup.

Use `workspace_access revoke` with the handle before rotating an active token.
Revocation stops new writes. An accepted reading remains visible to authorized
readers until its own deadline. To connect Operations, stage the owner package
and configure the route as above using a **separate** token issued without
`--publish`. The consumer cannot publish with that token. The native owner
supports bounded `watch=1` waits for publication and expiry. Python owners and
routed plans continue to refresh periodically. The publisher name is an
operator-authorized identity; it provides no hardware attestation.

### Retain a bounded sample window

[Temperature Monitor](../examples/delivery/temperature-history.json) uses
`retention: 4` for the `air` publisher and three read-only statistics. Bundle
and admit `temperature-history` with workspace and document capabilities.
Issue the publisher token as above using `--workspace temperature-history
--surface overview --binding air --publish`. Submit four samples with strictly
increasing timestamps. For example:

| Accepted values (Cel) | Current | Minimum | Maximum | Mean |
|---|---:|---:|---:|---:|
| -18.00, -17.00, -19.00 | -19.00 | unavailable | unavailable | unavailable |
| add -16.00 | -16.00 | -19.00 | -16.00 | -17.50 |
| add -20.00 | -20.00 | -20.00 | -16.00 | -18.00 |

Choose an integer retention of 2–256 accepted samples. On each publication
SQLite inserts the sample and evicts older rows in the same transaction as
the latest observation. The limit applies per principal, pinned workspace
and input binding. The history table uses SQLite JSON functions. It is
created at publisher provisioning, so use the updated SDK to issue the token.

To declare a statistic, copy the input binding, give it its own ID and label,
set `input` to the publisher binding ID and add `statistic` to the copied
measure. Supported operations are `minimum`, `maximum` and `mean`. The other
measurement fields, source and target must match. A statistic cannot be an
input or receive publications. A mean uses the declared decimal scale and
rounds halfway cases to the even last digit.

Without a `window` the statistic counts observations regardless of elapsed time. Freshness applies
to the newest sample. If it expires, all statistics clear until a new sample
arrives. Earlier retained samples can still contribute after a gap. Use this
only when the last N readings are meaningful regardless of their spacing.

To share only the mean, issue a **read** credential for `average` and route
that binding. The owner computes it; retained rows never travel in the plan.
Routing `air` alone leaves its local statistics unavailable. Each remote
statistic needs its own route and credential. Consider what successive
results can reveal about the underlying values before sharing.

### Limit statistics to recent observations

[Cold Room](../examples/delivery/temperature-window.json) retains 64 samples
and computes the low, high and arithmetic mean over the last minute. Bundle
and admit `temperature-window` as above and publish to `overview` binding
`air`. Each derived binding adds these fields to its measure (shown for the mean):

```json
{
  "statistic": "mean",
  "window": {"durationMs": 60000, "minSamples": 3}
}
```

Choose a duration from one second to 24 hours and a minimum from one up to
the input retention limit. Use the latest SDK for publisher provisioning.
Size retention for the highest number of accepted samples in the interval.
If more samples arrive than fit, the service withholds the statistic until
the last discarded observation leaves the window. A single timestamp per
input tracks this boundary. The current value remains independently available.

For example, four observations `-18.00`, `-17.00`, `-19.00`, `-16.00` produce
`-17.50`. When the first ages out the mean becomes `-17.33`. When the next
ages out there are only two samples, so the mean clears. This example assumes
the newest observation is still fresh. Cold Room requires a sample within
30 seconds even though its statistics cover 60 seconds. The minimum count
does not guarantee evenly spaced samples or continuous monitoring.

Successful windowed readings expose the sample count and the oldest and
newest contributing timestamps. A scoped statistic grant shares these details
with the result. The native owner can wake waiting readers at the next window
change. Routed and Python plans use periodic refresh, so the displayed value
can clear at its deadline before its replacement arrives.

### Count exceptions and enforce sampling gaps

[Freezer Checks](../examples/delivery/temperature-conditions.json) uses the
same publisher workflow with workspace `temperature-conditions`, target
`overview` and input `air`. It requests a mean and an exception count. Both
require at least three samples in the last minute and a maximum gap of 25
seconds. The example adds these fields to the exception binding's measure:

```json
{
  "statistic": "outside-count",
  "range": {"lower": "-20.00", "upper": "-16.00"},
  "window": {"durationMs": 60000, "minSamples": 3, "maxGapMs": 25000}
}
```

The endpoints are allowed. For example, at ages 45, 25 and 5 seconds,
`-20.00`, `-16.00` and `-18.00` produce **0 samples** outside the range.
A subsequent `-14.00` adds one exception. The count is per observation;
consecutive exceptions each count. It does not measure time spent outside
the range. Keep the source unit and precision in the descriptor so a peer
can check the exact thresholds. The count itself is an unsigned integer
string. Use `exceptions` when issuing a read credential for just the count.

`maxGapMs` is optional on elapsed statistics. It applies from the start of
the window to the first sample, between samples, and from the newest sample
to now. If any gap is too large, the statistic is **Unavailable**, even if
the minimum count is satisfied. The current reading has its own freshness
deadline and can remain available. Consumers trust the owner to check gaps
between samples, since individual timestamps stay on the owner.

### Detect sustained excursions

[Freezer Watch](../examples/delivery/temperature-sustained.json) shows the
current observation, a count of exceptions and whether all qualifying samples
are on the same side of the allowed interval. Bundle and admit
`temperature-sustained`, then issue the publisher token for `overview` binding
`air`. Use `excursion` for a delegated read of the condition alone.

The condition's measure adds the following to the input descriptor:

```json
{
  "statistic": "sustained-outside",
  "range": {"lower": "-20.00", "upper": "-16.00"},
  "window": {"durationMs": 60000, "minSamples": 3, "maxGapMs": 25000}
}
```

| Observations in the last minute | Result |
|---|---|
| Three readings of −15.00 at ages 45, 25 and 5 seconds | Sustained |
| Those readings plus a new reading of −16.00 | Not sustained |
| Readings of −21.00, −15.00 and −21.00 at the same three ages | Not sustained |
| All readings above the upper bound, but a 30-second gap | Unavailable |

The endpoints are inside the allowed interval. A result of **Not sustained**
can include an unsafe current temperature. Check the current reading and
exception count separately. **Unavailable** means the owner cannot establish
the result. The sampling policy cannot establish what happened between
observations. This read-only evaluation neither records incidents nor sends
notifications or control commands.

### Record and acknowledge incidents

Bundle and admit [Freezer Incidents](../examples/delivery/temperature-incidents.json)
as `freezer-incidents` with workspace and document grants. Issue a publisher
credential for `overview` / `air` as above. The `excursion` binding opts into
local recording with this field alongside `measure`:

```json
"incident": {
  "schema": "org.ozma.incident/1",
  "trigger": "publication",
  "retention": 8,
  "acknowledgement": "explicit"
}
```

Each accepted publication evaluates the condition in the same transaction.
Three high readings aged 45, 25 and 5 seconds open incident 3. Another high
reading leaves it open. A new reading of −16.00 makes the condition false and
marks the incident recovered. A gap giving an unavailable result preserves
the incident. Time alone can change the displayed condition but never updates
the incident. Recovery means the sampled condition stopped qualifying; check
the current temperature separately before drawing safety conclusions.

The owner shows the latest incident even after recovery. A local operator
can grant or withdraw permission to acknowledge it independently of reading
and publishing permissions. Run the first command to allow the button, and
the second to revoke access:

```sh
python -m ozma_sdk.incidents grant "$ROOT" --principal alice --workspace freezer-incidents --binding excursion
python -m ozma_sdk.incidents revoke "$ROOT" --principal alice --workspace freezer-incidents --binding excursion
```

The control sends authenticated `POST /incidents/ack` with the usual
`X-Ozma-Action: 1` header and a JSON object (at most 1024 bytes) containing
`principal`, `workspace`, `binding`, package `pin` and integer incident `id`.
On success the owner returns the incident receipt. Retrying the same latest ID
preserves the original acknowledgement timestamp. On 409 refresh the reading
and review the new incident. On 403 check grants and package identity.
Acknowledgement does not clear the condition or send any external command.
The owner retains up to eight incidents here, including unacknowledged ones;
older records are evicted. Only the latest can be acknowledged. Delegated
readers see the condition alone. Keep the input and condition local.

### Register maintenance requests on opening

Bundle and admit [Freezer Maintenance](../examples/delivery/temperature-maintenance.json)
as `freezer-maintenance`. Its `excursion` binding adds this `response` inside
`incident`:

```json
{
  "schema": "org.ozma.incident-response/1",
  "on": "open",
  "operation": "request-maintenance",
  "provider": "local-register"
}
```

Grant permission **before** publishing the readings that will open an incident:

```sh
python -m ozma_sdk.incidents grant-response "$ROOT" --principal alice --workspace freezer-maintenance --binding excursion
```

Use a publisher credential for `overview` / `air`. Three readings of −15.00
at ages 45, 25 and 5 seconds on a fresh installation should display
**Maintenance request 3 recorded locally**. Without the separate grant, the
same observations open incident 3 and show **Maintenance request withheld**.
A grant issued later applies only to future openings. Acknowledgement permission
is independent. Inspect retained requests or withdraw permission with:

```sh
python -m ozma_sdk.incidents requests "$ROOT" --principal alice --workspace freezer-maintenance --binding excursion
python -m ozma_sdk.incidents revoke-response "$ROOT" --principal alice --workspace freezer-maintenance --binding excursion
```

The operator command reads the local installation and lists requests newest
first for the current authorized pin. Withheld decisions are excluded. A
request survives recovery until incident eviction (eight incidents here,
including withheld openings). No technician is contacted and no equipment
command is sent. Use a separate archival system if permanent evidence is
required. Do not use this bounded register as a work queue.

### Queue local maintenance work

[Freezer Queue](../examples/delivery/temperature-queue.json) adds the following
field inside `incident.response`. Its work survives incident and register
eviction. The queue shares the installation's SQLite database.

```json
"queue": {
  "schema": "org.ozma.maintenance-queue/1",
  "capacity": 8,
  "leaseMs": 30000,
  "maxAttempts": 3,
  "retryMs": 5000
}
```

Admit `freezer-queue`, issue a publisher token for `overview` / `air` and
grant the response before opening incidents. Run these commands only from a
trusted local account with access to the installation:

```sh
python -m ozma_sdk.incidents grant-response "$ROOT" --principal alice --workspace freezer-queue --binding excursion
python -m ozma_sdk.maintenance --root "$ROOT" --principal alice --workspace freezer-queue --binding excursion jobs
```

With the same options, `claim` returns JSON null when there is no eligible
work, or a private lease containing `pin`, `id`, `attempt`, `deadline` and
`token`. Keep the output out of logs. Pass the token on standard input to
`finish PIN ID completed`, `finish PIN ID failed` or `finish PIN ID retry`.
The Python API in `ozma_sdk.maintenance` offers the same operations. Use
`retry` only for a known retryable failure. Claims and results require the
current response grant. Revocation stops new claims and finishes; authorized
readers can still inspect job status.

If the deadline passes without a confirmed outcome, inspect the original
operation independently. Use `resolve PIN ID completed` or `resolve PIN ID failed`
when verified. Choose `resolve PIN ID retry` only when repeating is safe.
The owner never assumes that an expired lease means the operation failed.
Expired leases appear as `unknown` on refresh; worker commands persist that
transition. The local CLI trusts the person with installation access.

When all slots hold unresolved jobs, the latest incident shows **Queue full ·
Not queued**. Its maintenance request remains in the bounded register. Review
it manually: freeing a slot will not dispatch it later. A future opening can
reuse the oldest completed or failed slot. There is no automatic background
worker, remote execution or notification in this profile.

### Dispatch service requests through a provider

[Freezer Dispatch](../examples/delivery/temperature-dispatch.json) opts into a
provider-bound queue. Deploy the updated SDK and admit `freezer-dispatch`.
Set up publication on `overview` / `air`. Before publishing, grant registration
and separately choose whether Alice can administer jobs or run dispatch:

```sh
python -m ozma_sdk.incidents grant-response "$ROOT" --principal alice --workspace freezer-dispatch --binding excursion
dispatch() {
  python -m ozma_sdk.maintenance_dispatch "$1" "$ROOT" \
    --principal alice --workspace freezer-dispatch --binding excursion "${@:2}"
}
dispatch grant --role control
dispatch grant --role execute
dispatch jobs
```

The helper uses Bash. Granting control shows **Suspend job**, **Resume job**
and **Cancel job** for eligible work, including retained jobs under older
incident IDs. Expand an older job in the browser to see its controls. Retained
jobs can be managed using `dispatch suspend --pin "$PIN" --id 3 --revision 0`
and the analogous `resume` and `cancel` commands. Use the actual pin, job ID
and revision from `jobs`. A stale revision returns 409 on the authenticated
`POST /maintenance/control` endpoint. Its JSON fields are `principal`,
`workspace`, `binding`, `pin`, `id`, `revision` and `action`. Cancellation is
terminal and only applies to pending or suspended jobs. Work already running
or awaiting reconciliation cannot be cancelled by this control.

Run one pass or invoke `due` periodically from a trusted user timer:

```sh
dispatch run --ledger "$ROOT/service-requests.sqlite"
dispatch due --ledger "$ROOT/service-requests.sqlite" --cpu-seconds 10 --memory-mib 256 --file-mib 64
dispatch jobs
dispatch revoke --role execute
```

Use one dedicated private ledger path for the queue's lifetime. `due` uses the
SDK scheduler with `retryMs` as its interval; no timer is installed for you.
The Unix CLI bounds process CPU time, virtual address space and individual file
size, not total disk use. The queue limits concurrent leases and jobs per pass.
Its local ledger refuses new operations at `receiptCapacity` and preserves
existing evidence. A full ledger produces a failed job. Back it up and review
capacity before deployment. Generic maintenance workers cannot claim these
jobs. Removing the response grant withdraws both provider roles.

Each accepted job stores a stable operation ID. The dispatcher first checks
the provider for an existing receipt. If submission is interrupted, the next
eligible pass looks up that ID without resubmitting. Unknown results stay
unknown until evidence is available. A completed job here means the provider
accepted the service request. It does not certify a repair.

**Optional Ozagia integration:** declare `provider: "ozagia-console"` in
`dispatch` and admit that revision separately. Supply `--ozagia FILE` instead
of `--ledger`. The private operator JSON file contains the loopback console
`port`, its `token` and `execute: true`. Use a dedicated project and account.
This can launch a real agent session or create an approval request. It sends
a fixed review request keyed by the operation ID. The adapter can reconcile
visible approval requests; a direct session whose submission reply was lost
may require manual inspection. Truncated request listings fail closed. The
console controls its own storage, authorization and resource limits. Only
fixture testing has been performed for this adapter.

### Dispatch to the local ledger without Python

After admission and grant provisioning, use the native delivery binary for
either an immediate `run` or a scheduled `due` pass. No HTTP server or Python
interpreter is required on the dispatch path. Use the same private ledger and
owner state directory for every invocation, including when switching runtimes.

```sh
ozma-delivery dispatch due "$ROOT" \
  --principal alice --workspace freezer-dispatch --binding excursion \
  --ledger "$ROOT/service-requests.sqlite" \
  --cpu-seconds 10 --memory-mib 256 --file-mib 64
```

`due` shares `dispatch-schedule.sqlite` with Python. Both implementations use
the principal, workspace, binding and admitted pin to select the same schedule.
A timer can invoke either binary. Only one caller acquires a due interval.
`run` bypasses the interval but still checks the execution grant, current pin,
concurrency limit, eligible time, batch size and job revision. The optional
limits above are the defaults; they can only lower existing process limits.

Output is a JSON array of `{id,state,receipt}` results. An empty array means
the pass handled no jobs. Check every result: a full ledger yields `failed`;
an interrupted submission or inconsistent record yields `unknown`. A nonzero
exit may follow a provider commit. Preserve the ledger and inspect the queue
before intervening. After the lease expires, the next eligible pass looks up
the original descriptor and verifies its receipt reference without submitting
again. Both runtimes use the same canonical descriptor and SHA-256 reference.
This consistency check does not authenticate an untrusted ledger. Keep its
file and parent directory under the operator's control.

Both dispatchers also accept `--remote FILE` and `--ozagia FILE`. The native
console binding requires the admitted `pin` in addition to `port`, `token`
and `execute: true`. Python accepts the same binding and legacy unpinned files.
Never substitute a new empty ledger to work around a full or damaged store.

### Run an independent service-request ledger

Change the dispatch provider to `remote-ledger` before bundling Freezer Dispatch.
Admit the new package and provision the response, control and execute grants for
its new pin. Run the following on the provider host in a private directory:

```bash
umask 077
python -m ozma_sdk.provider_service issue service.sqlite "$PIN" --ttl 3600 --capacity 64 > credential.json
python -m ozma_sdk.provider_service serve service.sqlite --port 18771
```

The service listens on IPv4 loopback. For another machine use an HTTPS reverse
proxy with a trusted certificate, bounded requests, rate limits and no logging
of Authorization. Forward `/provider/` and preserve the request headers.
The server handles one request at a time. Keep its SQLite database private,
dedicated and backed up. One ledger shares capacity across its credentials.
Each credential permits lookup, submission and cancellation for **all jobs of
its package pin**. Separate ledgers are appropriate for distinct trust domains.

Securely transfer just the issued secret into a mode 0600 JSON file on the
dispatch host with exactly `origin`, `pin` and `secret`. The origin is an HTTPS
origin without a trailing slash, or `http://127.0.0.1:18771` for local tests.
Keep the handle for revocation. Rotate by issuing a replacement, installing it
atomically and running `python -m ozma_sdk.provider_service revoke service.sqlite "$HANDLE"`.
Secrets expire after 1–86400 seconds; up to 16 can be active per ledger.

Before the first dispatch, optionally compare up to eight explicit bindings:

```bash
python -m ozma_sdk.remote_provider "$PIN" site.json backup.json --capacity 64 --minimum 8 --prefer-loopback
```

This prints the compatible file with the most remaining slots, preferring
loopback when requested. It reserves no space. Use the chosen ledger for the
queue's lifetime. Automatic switching could duplicate a request across stores.

```bash
ozma-delivery dispatch due "$ROOT" --principal alice --workspace freezer-dispatch \
  --binding excursion --remote site.json
dispatch admin
dispatch stop-remote --remote site.json --pin "$PIN" --id 3 --revision 1
```

`dispatch` above is the Bash helper defined earlier. `admin` requires control
and displays retained jobs, eligible actions, exceptions, receipts, the provider
policy and scoped worker metadata. Generic workers are excluded from provider
queues. `stop-remote` requires both control and execute; supply the current ID
and revision of a running or unknown remote job. It attempts to reserve that
operation ID as cancelled. If acceptance already won, the command reports
completion. A stale or missing reply requires fresh inspection and reconciliation.
Neither command can stop an Ozagia session or undo an accepted maintenance request.
Cancellation records consume capacity. When a provider advertises zero free
slots the dispatcher still reconciles uncertain work and defers new submissions.

### Native provider installation and recovery

The native binary can own the same private remote ledger as the Python service.
Use an operator-owned directory. Keep the issued secret outside application
packages, web responses and logs. The command below creates a new credential;
for rotation use a fresh output filename and revoke the old handle only after
the replacement works.

```bash
umask 077
ozma-delivery provider issue service.sqlite "$PIN" --ttl 3600 --capacity 64 > new-credential.json
ozma-delivery provider status service.sqlite
ozma-delivery provider serve service.sqlite --port 18771
```

The server prints its loopback origin on startup. Use port 0 for an ephemeral
port. For cross-machine access terminate TLS at a trusted reverse proxy. The
optional `caPem` field in the private HTTPS client configuration contains one
PEM CA certificate and replaces the default trust roots for this binding.
The client still checks the server name. The 4096-byte configuration limit
includes this field. A native client can also initiate cancellation:

```bash
ozma-delivery dispatch stop-remote "$ROOT" --principal alice \
  --workspace freezer-dispatch --binding excursion --remote site.json \
  --pin "$PIN" --id 3 --revision 1
ozma-delivery provider revoke service.sqlite "$OLD_HANDLE"
```

**Upgrade provider and dispatcher together.** Capabilities now include a
random `installation` identifier persisted in the ledger. The first compatible
dispatch binds the owner's principal, workspace, package pin and binding to
that ID. Verify the original ledger before the first upgraded pass, including
for existing queues. A changed address or credential can still reach the same
ledger. A different installation fails before claiming work. This check assumes
a trusted endpoint and cannot distinguish cloned or rolled-back databases.

The native Administration application's Queue tab reports grouped states,
worker credential counts and receipt counts. `provider status` reports storage,
capacity and credential counts without revealing secrets. Credentials remain
under local operator control. Copy evidence on demand with:

```bash
python -m ozma_sdk.provider_replica service.sqlite evidence.sqlite
```

This validates and copies accepted and cancelled decisions without credentials.
Repeat against the same destination to append new decisions. Divergent history
or a changed installation aborts the transaction. This offline copy is for
inspection; keep a separate consistent backup of the authoritative database.
No automatic promotion or live failover is supported.

On Linux run `PYTHONPATH=python python3 tools/check_native_provider.py /path/to/ozma-delivery --directory /path/to/test-volume`
from the SDK checkout to measure a disposable native server. The harness
registers 64 decisions, repeats submissions and lookups, kills the server,
then verifies all 64 after restart. It reports CPU time, peak resident memory,
process write accounting and database size. Process termination does not
simulate a power cut or measure physical flash wear.

For unknown Ozagia operations, both clients check visible approvals and can
then use `POST /api/runs/lookup` on a compatible Ozagia Console. The console
checks actor, project, exact request and target, and verifies the turn with
the agent service. Recovery depends on the retained idempotency window and
current authority. Missing evidence leaves the operation unknown.

### Provision a simple application on a native host

Start with an initialized host, existing users and an authenticated OzmaPack
pin obtained through a trusted channel. `admit` selects one self-contained
manifest (up to 64 MiB per image); it creates no grants. Use `notes`,
`markdown`, `contacts`, `calendar` with default generated records, or a plain
`calculator` manifest. The generated reference profiles are reproduced by
`PYTHONPATH=python python3 tools/build_native_profiles.py` from the SDK checkout.
Other kinds, custom save intent, files, workspace composition and privileged
capabilities still use the full Python admission path.

```bash
ozma-delivery provision admit "$ROOT" notes.ozro "$PIN" team-notes
ozma-delivery provision inspect "$ROOT" "$PIN" team-notes
ozma-delivery provision grant "$ROOT" team-notes "$PIN" alice
ozma-delivery provision upgrade "$ROOT" updated.ozro "$NEW_PIN" team-notes "$PIN"
ozma-delivery provision revoke "$ROOT" team-notes "$NEW_PIN" alice
```

Grant and revoke operate on view-only entries. Upgrades require the expected
previous pin and unchanged application ID and kind. Existing privileged grants
block the upgrade. A pin authenticates only what the operator trusts it to
identify; the native loader reads the selected resource, not every unused
resource in the package.

### Select, replicate and distribute provider evidence

```bash
ozma-delivery provider select "$PIN" --capacity 64 --minimum 8 --prefer-loopback site.json alternate.json
ozma-delivery provider replicate service.sqlite baseline.sqlite
python -m ozma_sdk.provider_pack export baseline.sqlite first.ozro
python -m ozma_sdk.provider_pack apply first.ozro "$FIRST_PIN" receiving.sqlite
ozma-delivery provider replicate service.sqlite later.sqlite
python -m ozma_sdk.provider_pack export later.sqlite increment.ozro --base baseline.sqlite
python -m ozma_sdk.provider_pack apply increment.ozro "$INCREMENT_PIN" receiving.sqlite
```

Select only before binding. Selection considers up to eight private bindings;
ties use input order. Keep the baseline unchanged. Each export requires a new
image path and prints its pin. Communicate pins independently of the media.
The delta contains only new decisions. Applying requires the exact predecessor
or an exact replay. Neither evidence files nor replicas carry provider credentials.
Treat them as private operational records. Replicas cannot issue credentials or
serve as automatic replacements for a lost authority.

### Planned provider handoff

Stop dispatch timers and quiesce both provider services. Back up the ledger;
use trusted local filesystems with SQLite locking and stable device/inode IDs.
The operator must have both databases available on one system. Record the
source `installation` from `provider status`. The destination must be new.

```bash
python -m ozma_sdk.provider_transfer prepare next.sqlite
# Save the returned target value as TARGET. Keep the prepared file in place.
python -m ozma_sdk.provider_transfer move service.sqlite next.sqlite handoff-copy.sqlite "$INSTALLATION" "$TARGET"
```

**The move permanently retires the source before activating the destination.**
It revokes the old credentials and blocks new registrations and credential
issuance there. A failed copy can leave both sides unavailable. Correct the
copy problem and repeat the move with the same source, prepared destination,
installation and target value. After success issue new credentials on the
destination, update the operator binding, verify status and resume dispatch.
The destination preserves the installation ID and all decisions. Never start
a restored pre-transfer backup alongside the new owner. This protocol assumes
trusted operators and intact databases; it cannot fence independent clones or
recover an unavailable source without an external ownership decision.

### Provider Capacity workspace

Bundle and admit [Provider Capacity](../examples/delivery/provider-telemetry.json)
with workspace and document grants. Issue individual publish-only credentials
through `ozma_sdk.workspace_access issue` for `provider-telemetry`, surface
`overview`, and each desired binding. Store a private 0600 JSON array with
entries such as `{"metric":"used-slots","token":"<issued token>"}`. Supported
bindings are `used-slots`, `remaining-slots`, `database-bytes`, `cancellations`,
`active-credentials` and `retired`. The last is 1 after source retirement.

```bash
python -m ozma_sdk.provider_telemetry service.sqlite "$ROOT" --tokens telemetry.json
```

Each invocation samples once and publishes individual observations. Use an
operator timer for continued publication. Readings refresh every five seconds
and expire after one minute. The native Administration Queue tab also shows
bound installation and package prefixes with scope counts. Use the full IDs
from operator commands when authorizing migration.

### Native workspace admission and telemetry

The native host accepts the exact composed Provider Capacity and Freezer Dispatch
profiles shipped with this SDK. Generate packages with the SDK `bundle` function
from `examples/delivery/provider-telemetry.json` or `temperature-dispatch.json`.
Pass the independently trusted image pin. The following operation explicitly
grants workspace and child document access to an existing non-guest account:

```bash
ozma-delivery provision workspace "$ROOT" capacity.ozro "$PIN" provider-telemetry alice
ozma-delivery provider telemetry service.sqlite "$ROOT" --tokens telemetry.json --pid "$PID"
```

The runtime checks the workspace, Application IR, InterfaceIntent and both
document resources against compiled digests. Schema setup comes from the
compiled profile. Editing the example requires rebuilding the profile with
`PYTHONPATH=python python3 tools/build_workspace_profiles.py` and recompiling.
For other compositions use the trusted recipe workflow below. Measurement, incident response
and dispatch grants are separate from workspace installation.

The native collector supports the six ledger metrics above plus Linux
`cpu-ms`, `rss-kib` and `write-bytes` with `--pid`. Use the correct provider
PID: the command checks the current user and executable, but cannot establish
which ledger that process serves. Supply one matching token per desired metric.
Counters are cumulative for this process. Publication commits each sample
separately; check freshness after an interruption.

### Native validation of document workspaces

For a pinned workspace of 2–12 documents without data bindings or incident
policies, the Rust host can now install directly:

```bash
ozma-delivery provision workspace "$ROOT" "$IMAGE" "$PIN" "$APP" alice --documents-only
```

The host reconstructs both Application IR and InterfaceIntent, including
selection, commands, save timing, retry, recovery and revision bindings.
Supported surfaces are rich text, spreadsheets, presentations and vector
canvases. Regenerate the compiled vocabulary with `python3 tools/build_intent_templates.py`
when updating shared commands. The same checks apply to recipes and bundled profiles.

For a workspace like `examples/delivery/project.json`, replace `--documents-only`
with `--data-only`. The Rust host checks the compiled data contract, approved
integer counts, read-only spreadsheet literals, money, timed cell quantities,
publisher quantities and their aggregate windows. If a count policy is present,
at least one count is required. The host derives summary sources and installs
the selected worker/summary tables and revocation triggers. Sustained-outside
incidents can declare acknowledgment, registration, queue and dispatch policy.
Installation does not grant publication or execution. Unknown policies and
write bindings are refused. The SDK examples `funded-project.json`,
`temperature-dispatch.json` and `provider-telemetry.json` exercise this path.

### Install another workspace without rebuilding the native host

On a trusted SDK build machine, validate the package and generate the recipe:

```bash
DIGEST=$(python3 -m ozma_sdk.workspace_recipe "$IMAGE" "$PIN" "$APP" recipe.json)
```

Deliver the image and recipe together. Authenticate **both** the package pin and
the recipe digest independently of that delivery. On the native host run:

```bash
ozma-delivery provision workspace "$ROOT" "$IMAGE" "$PIN" "$APP" alice \
  --recipe recipe.json --digest "$DIGEST"
```

The build machine runs admission in an isolated host. The recipient checks the
resource hashes, child revisions, membership, incident definitions and count
sources. Feature names select compiled schema statements. Unknown features fail
admission. This supports 2–12 documents within the existing workspace contracts;
the build machine remains trusted for data-binding admission and schema feature
selection. A digest supplied by an untrusted package author is insufficient.

### Native evidence exchange and transfer

```bash
ozma-delivery provider export baseline.sqlite first.ozro
ozma-delivery provider export later.sqlite increment.ozro --base baseline.sqlite
ozma-delivery provider apply first.ozro "$FIRST_PIN" receiving.sqlite
ozma-delivery provider apply increment.ozro "$INCREMENT_PIN" receiving.sqlite
ozma-delivery provider prepare next.sqlite
ozma-delivery provider move service.sqlite next.sqlite handoff-copy.sqlite "$INSTALLATION" "$TARGET"
```

The same planned handoff precautions apply as above. A failed copy after
retirement requires the original prepared target and nonce. The native writer
produces a single uncompressed evidence resource up to 2 MiB. Pins identify
individual images; independently exported images can have different pins.

### Pull scoped evidence from a native provider

```bash
umask 077
ozma-delivery provider issue-reader service.sqlite "$PIN" --ttl 3600 --capacity 64 > reader-credential.json
ozma-delivery provider sync reader.json "$PIN" 64 "$INSTALLATION" archive.sqlite
```

Use the reader secret in the private HTTPS binding format described above.
Reader credentials allow capabilities and `/provider/evidence` only. Dispatch
credentials cannot enumerate evidence. Each sync pulls up to four records for
one package pin, rechecking the previous boundary record. Repeat until `added`
is zero. The archive is scoped and cannot be promoted. If migration changes
the provider's row order, inspect the conflict and start a separate archive.

### Opt-in recovery with a separate ownership database

For a new deployment, choose either planned handoff or witnessed recovery.
Quiesce all servers before enabling recovery. Place the authority database
on a separate reliable, directly mounted local volume with POSIX locking and
durable SQLite rollback journals. Keep its absolute path stable. Do not use
WAL, network filesystems, independent snapshots or a second copy of the
authority file. Keep all files in private operator directories.

```bash
ozma-delivery provider guard service.sqlite /mnt/authority/owner.sqlite "$INSTALLATION" 0
ozma-delivery provider status service.sqlite
# After owner loss, use the last recorded epoch and a fresh destination path.
ozma-delivery provider recover replacement.sqlite /mnt/authority/owner.sqlite "$INSTALLATION" 1
```

Guard copies existing validated decisions and records epoch 1. Native decisions
then commit to both SQLite databases. Recovery checks the expected epoch,
restores the decisions, increments the epoch and binds it to the new file.
Record the returned epoch and issue new credentials. A failed command can
leave a newly created file; inspect status before retrying with a fresh path.
If the authority is unavailable, stop and restore access to the same authority.
This is a single trusted coordinator, with no automatic promotion or consensus.
Do not run older binaries, pre-guard backups or Python providers on guarded
installations. Physical loss during a multi-file commit is not qualified.

### Review operator intent before execution

`ozma-delivery provider plan FILE` validates a private JSON plan and prints its
contents and approval digest. Inspect the fields, then use
`ozma-delivery provider plan FILE --approve DIGEST` to execute those exact bytes.
This detects changes to the intent file; it does not authenticate the approver
or freeze the files referenced by the plan. Local operator permissions apply.
Use absolute paths and string values, for example:

```json
{"schema":"org.ozma.provider-admin/1","operation":"replicate","source":"/srv/ozma/provider.sqlite","replica":"/srv/ozma/copy.sqlite"}
```

Other operations: `guard`/`recover` (`ledger`, `authority`, `installation`,
`epoch`), `move` (`source`, `target`, `replica`, `installation`, `nonce`),
`sync` (`binding`, `pin`, `capacity`, `installation`, `archive`) and `revoke`
(`ledger`, `handle`). No shell command is accepted.

The native host's admin Queue tab lists up to 100 retained jobs subject to the
current user's control grants. Suspend, resume and cancel use the same revision
checks as workspace controls. To review an existing private plan locally in GTK4:

```bash
python3 -m ozma_sdk.provider_desktop --binary "$(command -v ozma-delivery)" /absolute/path/plan.json
```

Check the full paths and fields before enabling execution. An interrupted
operation may have committed; inspect the provider before approving a retry.
Use `--new` with a fresh plan path to author any of the six operations, then
review and approve. Use `--issue` or `--issue-reader` with a fresh output path
for a dispatch or evidence credential. The window displays only the handle and
status; protect the output file containing the bearer secret. A timeout may
leave an issued credential; check the ledger before retrying.

### Optional quorum provider (Rust or Python and etcd v3)

For a new installation, use a trusted etcd cluster with a majority available.
Protect its client API with mutual TLS and restrict the provider credentials to
`/ozma/provider/v1/INSTALLATION/`. Only trusted operators and provider processes
may write this prefix. Never point an existing installation at a fresh cluster,
restore outdated state over a live cluster or clone an active owner identity.
The dedicated local SQLite file stores credentials. Authoritative decisions live
in etcd; local replication, migration and SQLite witness commands do not apply.

Create a private configuration, substituting independent random 64-character
lowercase hex identifiers for installation and owner, and the actual package pin:

```json
{
  "endpoints": ["https://etcd-a.example:2379", "https://etcd-b.example:2379"],
  "ca": "/etc/ozma/ca.pem", "cert": "/etc/ozma/site.pem", "key": "/etc/ozma/site.key",
  "installation": "INSTALLATION", "owner": "OWNER", "epoch": 1,
  "pin": "PIN", "capacity": 64, "ledger": "/srv/ozma/site.sqlite"
}
```

```bash
umask 077
python3 -m ozma_sdk.provider_service issue /srv/ozma/site.sqlite "$PIN" --ttl 3600 --capacity 64 > credential.json
python3 -m ozma_sdk.provider_quorum activate site.json
python3 -m ozma_sdk.provider_quorum serve site.json --port 18771
```

Alternatively, use these Rust commands with the same configuration. Choose one
activation command per epoch. Use absolute paths for all files. Configure the
gateway at the origin root and use PEM files with a single CA and client leaf.

```bash
umask 077
ozma-delivery provider issue /srv/ozma/site.sqlite "$PIN" --ttl 3600 --capacity 64 > credential.json
ozma-delivery provider quorum activate site.json
ozma-delivery provider quorum serve site.json --port 18771
```

Use a separate SQLite credential file and owner ID per site. Never use the
ordinary provider on this file. Quorum mode does not expose evidence paging.
Use the normal HTTPS reverse proxy for the loopback service. Plain HTTP etcd
endpoints are for isolated IPv4 loopback tests only. Reads can try alternate
gateways; put a healthy gateway first for writes. If a write times out, inspect
ownership or look up the original operation before retrying.

To promote another site, keep the same cluster, installation, pin and capacity,
use a fresh owner ID and credential file, and increment the epoch by exactly one.
Run `activate`, then `serve` at that site. Concurrent promotions compare the same
state revision; only one can commit. Changing owner fences older writers. During
elections or loss of quorum, operations may return 503. Promotion is manual by
default.

### Opt-in automatic takeover

First activate one owner as above. Instead of starting `serve` directly, add
`"failover":{"ttl":15,"expectedOwner":"CURRENT_OWNER_ID"}` to its private
configuration and the planned successor's configuration. Substitute the actual
64-character lowercase hex owner ID. Use the same TTL (5–60 seconds), cluster,
installation, pin and capacity. Set the successor's owner to a fresh ID, its
epoch to the next integer and its ledger to a separately credentialed file.
Run on each respective site:

```sh
python3 -m ozma_sdk.provider_failover site.json --binary /usr/bin/ozma-delivery --port 18771
```

The Python supervisor launches the native provider. Wait for the candidate's
`{"standby":"armed"}` before relying on takeover. It must observe a live
lease for the configured predecessor. Subsequent absence permits a transaction
comparing the ownership revision and absence of the lease key. A concurrent
decision, new lease or other winner prevents that transaction. A majority is
required. The epoch fences stale decisions even if a former child process
survives. Stopping the active supervisor can trigger takeover. Disable standby
first for planned downtime. Use a service manager that stops the entire process
group. On errors inspect authoritative state before restart. After promotion,
set the new active configuration's expectedOwner to itself before restarting
it and provision a fresh standby. Routing, client credentials, automatic failback,
and geographically separated qualification are separate operator concerns.

### Route clients to the active provider

Use independently issued dispatch credentials for each site. For Rust dispatch,
pass a private mode-0600 route file to `--remote` instead of a single binding:

```json
{"schema":"org.ozma.provider-route/1","pin":"PACKAGE_PIN","installation":"INSTALLATION_ID","sites":["/srv/ozma/primary.json","/srv/ozma/standby.json"]}
```

Replace the placeholders with the trusted 64-character lowercase hex values.
The Python maintenance dispatcher accepts `--remote primary.json --alternate
standby.json --installation INSTALLATION_ID` for `run` and `stop-remote`.
Up to eight sites may be configured. Clients check package, installation and
capacity before use. Unavailable sites can be skipped; a different installation
or denied credential stops selection. After an uncertain mutation, reconciliation
uses lookup of the original descriptor. No automatic second submission is sent
by the routing layer. Keep the provider credentials and TLS roots private.

### Approved return to a preferred site

The Python `RoutedLedger` accepts `policy='sticky'` (default) or `'preferred'`
to retry sites in configuration order, and `cooldown=0..300` seconds to defer
failed capability probes. Authorization failures stop selection. Native
`org.ozma.provider-route/1` configurations can also set `policy` and `cooldown`.
Rust defaults to `preferred` and zero seconds to preserve configuration order.
`sticky` starts each selection at the last successful site. Unavailable sites
are skipped until their cooldown expires. Each native client holds at most
eight failure timestamps. Restarting the client clears this history. Ambiguous
mutations still use lookup-only reconciliation.

For opt-in failback prepare a private preferred-site configuration with the
same installation, pin and capacity, the **next** epoch, the preferred site's
own owner ID as both `owner` and `failover.expectedOwner`, and a compatible
credential ledger. Add this field, substituting the current owner ID:

```json
{"failback":{"enabled":true,"predecessor":"CURRENT_OWNER_ID","healthyPolls":5}}
```

Review the file and supply the approved SHA-256 of its exact bytes:

```sh
python3 -m ozma_sdk.provider_failback preferred.json --approve "$DIGEST" \
  --binary /usr/bin/ozma-delivery --port 18771
```

The coordinator requires 3–60 consecutive readiness checks, a live leased
predecessor and unchanged operator approval. It checks the local executable,
loopback port and ledger credentials. These checks do not prove proxy reachability
or guarantee a successful child launch. The transfer compares both state and
liveness revisions in one transaction, fences the predecessor, retains receipts
and starts the preferred site's supervisor. Use a service manager. If startup
fails after transfer, inspect authoritative state and restart the winning site
at its committed epoch. A missing predecessor lease calls for the separate
failover protocol. A digest is a change detector; local operator authorization
is still required. This is a single approved transition, with no failback loop.

### Linux device qualification

Use an existing private test directory on the device's target filesystem:

```bash
PYTHONPATH=python python3 tools/qualify_provider_device.py --binary "$BINARY" \
  --directory "$TESTDIR" --passes 4 --phase prepare
# After an operator-controlled reboot:
PYTHONPATH=python python3 tools/qualify_provider_device.py --binary "$BINARY" \
  --directory "$TESTDIR" --passes 4 --phase verify
```

The harness creates an isolated subdirectory and never initiates a reboot.
Verification checks the installation and both original receipts by lookup.
`same-boot` leaves the evidence available for later verification. Use `run` in
a separate empty location for workload and process restart measurements alone.
For repeated runs use `--phase endurance --cycles 5` (maximum 100). Add
`--require-arm` to refuse a host reporting a non-ARM architecture. Kernel write
accounting does not measure physical flash wear. Record device and power-cycle
conditions independently.

### Run a worker without Python

After package admission and grant provisioning, the same release binary that
serves the application can manage work locally. These one-shot commands open
the existing `host.sqlite` directly. They start no HTTP listener and require
no running delivery service. Use the installation owner's account; the
`--principal` option selects a grant scope and does not authenticate the caller.

```sh
worker() {
  ozma-delivery maintenance --root "$ROOT" --principal alice \
    --workspace freezer-queue --binding excursion "$@"
}
worker jobs
```

| Command | Standard input | JSON result |
|---|---|---|
| `worker jobs` | None | Current jobs ordered by ID, with no lease secrets |
| `worker claim` | None | Private lease, or `null` when no work is eligible |
| `worker finish PIN ID OUTCOME` | Lease token on one line | Updated job receipt |
| `worker resolve PIN ID OUTCOME` | None | Reconciled job receipt for an unknown attempt |

Capture `claim` output privately and use its exact `pin` and `id`. Never log
the lease or put its token on the command line. Supply the token on standard
input (maximum 128 bytes including the newline). Outcomes are `completed`,
`failed` or `retry`. Command errors return a nonzero exit status. If the
receipt is lost, inspect `jobs` before repeating any work. Replaying a
successful `finish` with the original token and `completed` returns the same
retained receipt. A worker can claim in Rust and report through Python, or
vice versa, against the **same installation**. A matching package on a
different owner has its own leases.

### Delegate maintenance to a named worker

Use this procedure for workers without filesystem access to the owner. After
enabling the queue's response grant, provision a credential locally. Capture
stdout privately: it contains the revocation handle and the bearer secret.

```sh
python -m ozma_sdk.worker_access issue "$ROOT" --principal alice \
  --workspace freezer-queue --binding excursion --worker shift-one --ttl 3600
```

Give only the secret to the worker through a secure channel. Keep credentials
out of packages, URLs, logs and shell arguments. Use HTTPS outside loopback.
Worker IDs start with a lowercase letter and contain up to 48 lowercase ASCII
letters, digits and hyphens. Each queue scope allows 16 live credentials, one
per worker ID. TTL is 1–86400 seconds. Allow enough time for the full lease.

Use `Authorization: Bearer <secret>`, `Content-Type: application/json`,
`X-Ozma-Action: 1` and a fixed content length of 1–1024 bytes. Use these
exact POST paths without query parameters:

* `/maintenance/claim` accepts a sequenced request as described below, or
  `{}` for legacy clients. A 200 reply contains `worker`, `pin`,
  `id`, `attempt`, `deadline` and a private `token`. A 204 has no body.
  A repeated legacy `{}` can reserve another job. Lost legacy claims require
  owner reconciliation after expiry.
* `/maintenance/finish` accepts exactly `pin`, integer `id`, `token` from
  the lease and `outcome` (`completed`, `failed` or `retry`). Use the same
  bearer credential that claimed the job. A 200 receipt includes the worker
  ID and job fields without the lease token. A matching sequenced finish
  returns the retained receipt for any of the three outcomes. A 409 signals stale or mismatched work; stop
  and reconcile locally. A 403 requires checking the credential and authority.

The worker cannot list jobs, resolve unknown outcomes, publish samples, read
documents or acknowledge incidents with this credential. To withdraw access:

```sh
python -m ozma_sdk.worker_access revoke "$ROOT" --handle="$HANDLE"
```

Revocation blocks subsequent finishes. A replacement with the same worker ID
cannot inherit a previous lease. An abandoned attempt remains running until
its deadline, then requires local reconciliation. Removing the response grant
invalidates its worker credentials even if the grant is later restored.
The service authenticates possession of the bearer secret. It does not attest
to a device or independently verify the reported operation.

### Recover a delegated operation

Upgrade the owner, then issue a worker credential with the updated provisioning
tool before using the new native client. Issuance installs the bounded recovery
table. Finish outstanding legacy work before rotating credentials. Use one
credential per execution slot and keep the same state directory across restarts.
The client never falls back to a legacy claim after a rejection.

The native client persists a monotonically increasing `sequence` and a fresh
private `token` before each claim. The initial sequence is 1. A repeated POST
with the same pair retrieves the original live lease without extending its
deadline or incrementing its attempt. An empty poll also consumes a sequence:
repeating it returns 204 even if new work has arrived. The owner retains only
the latest sequenced decision and finish receipt per credential. A new poll
replaces that record. Never mix legacy and sequenced calls on a credential.

If a claim reply is lost, run `remote_worker recover` using the function below.
It resends the saved pair. If the first request never reached the owner, this
can acquire the first lease for that request. If the lease has expired, stop
and inspect the owner. `recover` cannot recover legacy journals lacking the
original pair. A matching `finish` replay returns the historical receipt even
if a different worker has since claimed the retry. This receipt describes the
original transition, not the current job state.

### Run the native client on a separate worker

Use `ozma-delivery remote-maintenance` on a Unix worker with no installation
database. Supply the owner origin (HTTPS without a path or trailing slash),
the admitted package's 64-character lowercase hex pin, the provisioned worker
name and a private file containing **only** the bearer secret. Use mode 0600
for the credential and a separate, dedicated directory with mode 0700 for
state. Both must belong to the worker account. Use trusted parent directories
and a local filesystem supporting advisory locks, atomic rename and fsync.
Keep clocks synchronized. Only `http://127.0.0.1:PORT` permits cleartext for
local tests. The client disables proxies and redirects and limits each POST to
five seconds, 1024 request bytes and 4096 response bytes.

```sh
remote_worker() {
  ozma-delivery remote-maintenance --origin "$OWNER_ORIGIN" \
    --worker shift-one --pin "$PIN" --credential "$CREDENTIAL_FILE" \
    --state "$WORKER_DIR" "$@"
}
remote_worker status
remote_worker claim
```

`status` reads the local journal without contacting the owner. `claim` prints
`null` when the queue is empty. A `claimed` record identifies one attempt;
repeating `claim` returns that same record while held. **Do not run the work
again just because the command returned a record.** Coordinate one executor
per directory; the lock covers each CLI invocation, not the interval between
commands. The client reports outcomes and never performs a repair itself.

After independently establishing the result, run `remote_worker finish completed`,
`remote_worker finish failed` or `remote_worker finish retry`. Only request a
retry if repeating the operation is safe. A confirmed receipt replaces the
lease and omits its token. Repeating the same finish returns that local receipt
until the next claim. The single-slot journal is private plaintext and is not
an archive. It is bound to origin, credential, worker ID and package pin.

| Local status | Recovery procedure |
|---|---|
| `claiming` | Further claims are blocked. Run `remote_worker recover` to repeat the saved request. On conflict inspect the owner queue and reconcile locally. |
| `claimed` | Check whether work already occurred before continuing. |
| `expired` | Stop and reconcile at the owner. |
| `finishing` | Repeat only the same `finish` outcome. Sequenced claims support `completed`, `retry` and `failed` receipt retrieval while retained. On conflict inspect the owner. |
| `completed`, `pending`, `failed` | The last reported outcome was confirmed. `pending` means the owner scheduled a retry. |

If the slot cannot be reconciled through `finish`, have the owner verify the
job and any external effect, resolve unknown attempts, revoke the credential
and provision a fresh credential and state directory. Securely retire the old
directory. Never clear an uncertain slot to force another claim.

### Delegate one reading

On the remote owner, an operator with host database access can issue a bearer
credential for one principal, package pin, workspace, target surface and binding:

```sh
PYTHONPATH=python python3 -m ozma_sdk.workspace_access issue "$ROOT" \
  --principal alice --workspace project --surface overview --binding slides \
  --ttl 900 --output "$PRIVATE_DIR/slides.token"
```

The CLI prints a revocation handle. It writes the secret to a new file with
mode 0600 and refuses to overwrite existing paths. Transfer the secret through
a protected channel. Keep it outside packages, source control, logs and URLs.
Anyone holding it can read that binding until expiry or revocation. The host
stores a digest and scope metadata. Lifetimes are in seconds, from 1 to 86400.
To invalidate the token before expiry use the handle printed at issuance:

```sh
PYTHONPATH=python python3 -m ozma_sdk.workspace_access revoke "$ROOT" "$HANDLE"
```

Both hosts accept `Authorization: Bearer …` only for scoped `GET /plan`
requests with `app`, `surface`, `binding` and `view=offers` or `view=readings`.
They check the parent and both surface grants. Removing or updating any of
those grants invalidates the token, even if the grant is later restored.
The native host rechecks expiry and authority on wake. The caller must clear
displayed values on failure; revocation cannot erase copies already received.

### Respond to saves in another tab

`"notifyOnSave":"same-origin"` alongside `refreshMs` requests an immediate
authorized refresh after a source save is acknowledged. Browser contexts
sharing a BroadcastChannel partition use a channel scoped to principal, pin,
workspace and source. The signal contains no reading. Periodic checks cover
missed signals, worker results, other devices and hosts without BroadcastChannel.

### Follow saves from another client

Set `"watchReadings":"prefer-owner"` alongside `refreshMs` to request
long polling from the authenticated delivery host. Project Workspace enables
this option. Open Overview and Budget in separate browser profiles signed in
as the same principal on the same host. A committed Budget change wakes a
waiting Overview without replacing the document editor.

The browser adds `watch=1` to conditional reading requests. The Rust host
subscribes before comparing the cursor. If unchanged, it can wait for a save
by this principal on an authorized source, for at most the shorter of the
declared interval and ten seconds. Waiting holds neither a database transaction
nor a blocking worker. On a matching save, timeout or notification overflow,
the host reauthenticates and resolves the plan again. Only authorized reading
responses carry data. `X-Ozma-Watch: resume` requests another conditional
read using the latest cursor. Without that header the browser schedules the
normal refresh interval. The Python host uses this fallback.

At most three of the native host's eight connections can wait. Additional
unchanged requests receive an immediate 204 without the resume header. Hidden
or offline views cancel their requests and discard readings. Reopening fetches
the current snapshot. Intermediate changes can coalesce.

Native readers also detect commits by other processes using the **same local
host database**, including Python delivery, a second Rust server, the count
worker and operator grant changes. Each admitted wait keeps one SQLite
connection in autocommit mode. It samples `PRAGMA data_version` before the
cursor check and compares it on the same connection every 500 ms. A changed
database causes a fresh authorization and scoped cursor check. Unrelated
commits do not end the HTTP wait or extend its original deadline. Local saves
also signal the existing in-memory channel immediately. This mechanism does
not replicate databases or require a network filesystem.

### Show counts from another surface

Declare a read-only `integer` binding with a `measure` in the workspace's
`bindings` array. For example, Project Workspace displays this count beside
the budget reading in Overview:

```json
{"id":"slides","label":"Briefing slides","source":"briefing",
 "measure":"slide-count","type":"integer","access":"read","targets":["overview"]}
```

`slide-count` totals saved slides across all documents on a presentation
surface. `document-count` counts saved documents on any supported document
surface. Both include the measure and integer type in the response. A new
collection returns zero. A saved blank document with null data counts as one
document and contributes no slides. Invalid slide lists return an unavailable
slide count. Editor defaults are excluded until committed. No document names,
slide text or other source content accompany these counts.

Counts and literals share the 16-binding limit, refresh policy, authorization
and cursor protocol below. Removing access to one source leaves other allowed
readings in place. Measures are a fixed vocabulary; expressions are rejected.

### Read a spreadsheet value from another surface

The optional workspace `bindings` array declares up to 16 read-only snapshots.
For example, [Project Workspace](../examples/delivery/project.json) includes:

```json
{"id":"budget-total","label":"Budget · A1","source":"budget",
 "document":"primary","row":1,"column":1,"type":"literal-text",
 "access":"read","targets":["overview","briefing"]}
```

Enter a literal in Budget A1 and open Overview or Briefing. The host reads
the committed value and source version when it resolves the target plan.
By default the value is a snapshot taken at open. Set `refreshMs` alongside
`bindings` to request periodic updates while visible (5,000–300,000 ms).
Project Workspace requests 10,000 ms. Open Overview in one window and edit
Budget in another to see the saved value change without disturbing the editor.

The browser and WebKit host use one request per visible target per interval,
scheduled after the previous response. `/plan?app=project&surface=overview&view=readings`
returns only principal, pin, target ID, revision and authorized readings. Both
grants are checked again. The host clears linked values on failure, when hidden
or offline, and on identity or package mismatch. Returning to the view or
reconnecting requests fresh values. Revocation takes effect on the next check;
this is polling, not an immediate invalidation channel. The separate GTK label
helper renders a snapshot supplied by its caller and has no refresh scheduler.

For conditional refresh, append `&since=initial` to the readings URL. The
response includes an opaque `cursor`. Send that value as `since` on the next
check while the displayed readings are still available. Both hosts recheck
grants and compare the latest scoped OzmaDelta points in the same read
transaction. The cursor covers the principal, package pin, target resource
and ordered authorized sources. An unchanged cursor returns HTTP 204 before
loading any spreadsheet payload. An unrelated surface write does not invalidate
it. Any source save, even to another cell, can trigger a full reading response.
An empty `readings` array replaces previous values after source revocation.
Discard the cursor when clearing the display, including on network failure.
The cursor is a cache validator and confers no authority. Writers must commit
state and its ledger point together through the delivery API.

The `org.ozma.workspace-cell/1` intent requires transient display. The target
document and its device copy omit the reading.

Rows and columns are one-based (up to 500 × 100). Only the initial document
of a new bound spreadsheet is marked `primary`. Renaming it preserves that
marker. Deletion, duplicate markers, legacy unmarked collections, empty cells,
formulas and values above 512 UTF-8 bytes show as unavailable. Other documents
never inherit the marker by position. The source writer controls the stored
collection, including this marker. This profile has no formula evaluation,
push subscription or write-back.

### Document workspace

`org.ozma.document-workspace/1` binds the selector to a local `document.select`
task. Selection never writes the collection. IDs are stable within a mounted
workspace, including after rename and deletion of adjacent documents. Reopening
the workspace starts a fresh selection. Storage remains `{files:[{name,data}]}`.

Both hosts use the same trusted `delivery_assets/workspace.js` state machine.
The browser runs it directly; `document_workspace.py` uses JavaScriptCore with
JSON input and native GTK widgets. No document or package supplies executable
code. The caller provides storage, confirmation and content rendering. The GTK
adapter handles selection, new, delete, undo, redo and save. The main desktop
editor still uses WebKit. The paired check also saves through GTK controls to
Rust and reopens the collection in Chromium for each of the five surfaces.

History covers content edits per document, with a shared bound of 50 entries
and 4,194,304 UTF-16 code units. Collection deletion has no undo. A save ticket
identifies an immutable payload; only a matching successful receipt marks that
generation saved. Later edits stay dirty. Conflicts preserve local changes.
Tickets and selection IDs are local bookkeeping, never authorization tokens.

`org.ozma.document-save/1` binds the commit control to the service save task.
Notes and Markdown share the Office save driver, preserving their plain string
payloads. A previous offline Notes/Markdown copy opens read-only until synced or
cleared; revision mismatches cannot sync. New device copies use the shared
recovery controls and reconnect automatically under the default policy.
The [default intent](../python/ozma_sdk/contracts/document-save.json) requests
600 ms idle, a five-second deadline during continuous editing, and flush on
departure, hiding, reconnect, close or shortcut. Retry events are separate;
conflicts suspend automatic writes. To author another policy use
`records(app, save_intent=policy)` and include both returned records in the
bundle. Earlier packages use the host's compatibility intent. The SDK rejects
unsupported effects, unsafe timings and automatic device retention.

Use **Suite layout** in the header to switch Writer, Sheets, Slides and Canvas
between **Ozma native** (default), **Office ribbon** and **Google Docs-style**.
The preference is local to the browser profile, origin and principal. Changing it
does not reload the active editor. See [workflow coverage](suite-layouts.md).

**Keep offline** (under **More** in Ozma native or **File** in the other layouts) opts the current browser profile into unencrypted local
storage of the whole application collection, including the plan. Anyone with
access to that profile can read it offline. The most recently checkpointed
collection opens on offline navigation. Remove the device copy before sharing
a profile. Without consent, unsent edits live only in memory. Conflicts offer
a JSON download and confirmed discard. The independent GTK adapter consumes
the timing policy; device storage and browser lifecycle events are browser-only.
See [known limitations](application-intent-bugs.md).

### Document commands

Edit `python/ozma_sdk/contracts/document-commands.json` to change command labels,
ordering and grouping for the five document surfaces. `delivery_intent.py`
includes the resolved controls in the revision and emits Application tasks,
InterfaceIntent controls and affinity groups. Labels live in the
`org.ozma.command-bar/1` extension. Save references the existing service task;
the other commands resolve to fixed local handlers. Package data cannot supply
code. Delete requires consent. Rebuild packages after changing the profile;
admission accepts the exact current profile, the previous command profile and
the original read/save profile. For old packages without command groups the
host supplies the same catalogue separately.

`delivery_assets/command_bar.js` and `command_bar.py` implement web and GTK
controls. The paired check compares button identities, labels and ordering in
Chromium, WebKit and GTK and exercises GTK callbacks with a recording handler.
The GTK control is tested independently; the desktop editor still uses WebKit.

This is partial intent coverage. Formatting execution, geometry, formulas, application
commands, offline sync, live projections and administrative mutations still
use the shared JS implementation. The GTK shell embeds WebKit and deliberately
has no app code. This verifies reuse across engines, not independent native
Widget IR rendering or full I3 qualification. Extend the shared intent and
widget contracts before implementing another renderer. Never fork the editors.

On Linux with PyGObject, GTK 4 and WebKitGTK 6.0:

```sh
PYTHONPATH=python python3 -m ozma_sdk.delivery_desktop https://ozma-test.hrdwrbob.net/login
```

For paired screenshots use an isolated Xvfb display, Playwright Chromium,
Pillow with XCB, jsonschema, and a release build of ozma-delivery. Use `CHROMIUM`
to override the Playwright executable. The test creates a disposable database,
checks both schemas, compares web responses with owner data and checks a
Chromium → desktop → Chromium Notes round trip with exactly two writes.

```sh
PYTHONPATH=python OZMA_NATIVE_DELIVERY="$PWD/rust/target/release/ozma-delivery" \
  xvfb-run -a dbus-run-session -- python3 tools/check_delivery_intent.py /tmp/ozma-pairs
```

## Findings and direction

The [Nextcloud navigation guide](https://docs.nextcloud.com/server/latest/user_manual/en/webinterface.html#navigating-the-interface) separates persistent app shortcuts and identity from app-specific actions. The [ownCloud web interface](https://doc.owncloud.com/webui/next/classic_ui/webinterface.html) also uses a shared app switcher. Adopt that separation. Take the document title and page canvas from Google Docs and the compact command grouping of the Microsoft 365 simplified ribbon. Keep Ozma's admitted plan as the sole source of destinations. A shortcut must never imply access to search, sharing, or sync services the host doesn't provide.

All five editors share one versioned `{files: [{name, data}]}` value. Switching documents preserves edits in memory; autosave commits the collection. Leave the separate admitted Files and Gallery resource views available.

## Design and SDK gaps

- Put identity, app title and navigation in compact shared chrome. Keep app names visible and the active app programmatically identifiable. Let long navigation scroll independently on phones.
- Enter directly into work. Use the document name as a switcher, keep creation, save state and editing tools close at hand. Move imports, downloads and destructive actions into a keyboard-accessible disclosure. Give Writer a readable paper width and leave room for wide grids and drawing surfaces.
- The delivery SDK has DOM helpers local to each script and inconsistent button, focus, spacing and status styles. Share CSS tokens and small native controls across editors. A new framework or public widget ABI would add packaging and offline-cache work without improving the current five mount functions. Future SDK work: consolidate lifecycle cleanup, dirty state and selection history behind a common editor contract before exposing third-party widgets.
- Qualify with Chromium: switch apps and documents, save/reload, export, keyboard dismissal, narrow viewport and load/conflict handling. Preserve generation checks, the existing payload and the host's asset allowlist.
