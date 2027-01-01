# Inference as a mesh resource — Python reference, 22 December 2026

See also the [browser and Web Worker WASM provider](inference-web.md) for
local embedding and positional classification dispatch.

An authenticated client asks for an inference result by task and limits. The
owner resolves a current model, provider, account, system and capacity pool,
reserves once, dispatches at most once per request ID, charges usage and
returns only the allowed route detail. A preview spends nothing. Missing
evidence or a conflicting lock means no dispatch. An uncertain provider
outcome holds its reservation until the owner reconciles it.

## Research and design choices

Review of primary documentation and paper abstracts, not replications. The
2026 arXiv papers below are preprints. Results on one benchmark are not
measurements of the models or installations in your mesh.

| Source | Consequence for this implementation |
| --- | --- |
| [LiteLLM Router](https://docs.litellm.ai/docs/routing) supports usage, latency, least-busy and cost-based strategies across deployments. | Model ID alone cannot represent availability. Index deployments separately and share pools and accounts across offers. |
| [OpenRouter provider selection](https://openrouter.ai/docs/guides/routing/provider-selection) separates provider restrictions, data policies, throughput preferences and fallback. | Separate mandatory filters from weights. Require host permission on each binding; never use fallback to bypass a pin. |
| [llm-d Router](https://github.com/llm-d/llm-d-inference-scheduler) and [Kubernetes inference extension](https://github.com/kubernetes-sigs/gateway-api-inference-extension) select endpoints with serving state and cache information. | Account for warm/cold switching and queue delay separately. Host supplies fresh telemetry; do not infer cache hits from model ID. |
| [RouteLLM](https://arxiv.org/abs/2406.18665) learns from preferences; [CodeRouteBench](https://arxiv.org/abs/2612.10245) assesses task-specific substitutability. | Bind model suitability to a task class. Accept measured scores, but distinguish profile matches from empirical pass probabilities. |
| [RouteBalance](https://arxiv.org/abs/2606.17949) studies joint model selection and load balancing; [ServiceDebt](https://arxiv.org/abs/2612.15521) finds equal token pressure can hide different TTFT. | Rank model and deployment jointly. Accept request-shape-specific latency estimates; active count alone cannot predict latency. |
| [Three Types of Cost-Aware LLM Routing](https://arxiv.org/abs/2612.07500) distinguishes marginal, individual and aggregate cost; [PBShareRouter](https://arxiv.org/abs/2612.18560) considers forgone future upgrades. | Separate per-request caps, shared window accounting and a host-supplied scarcity price. This is a transparent proxy; no learned dual prices or fairness guarantee. |
| [TwinRouterBench](https://arxiv.org/abs/2605.18859) and [trajectory-cost routing](https://arxiv.org/abs/2612.02027) examine downstream decisions and all-attempt costs. | Include failed attempts in accounting. Do not automatically repeat ambiguous calls. Evaluate whole tasks including repairs. |
| [Why LLM Routing Is Hard](https://arxiv.org/abs/2612.26120) shows noisy repeated samples can mimic specialization. | Keep this initial ranker deterministic. Require fresh held-out comparisons before activating learned routing. |

## Host and resource boundary

`ozma_sdk.inference_mesh.Mesh` is a private owner with a durable SQLite file.
One authority owns each mesh; every gateway sharing a budget or physical pool
must use that authority. Keep the database and sidecars private. Separate
meshes do not coordinate. Remote systems are bindings supplied by the host;
the module does not discover, authenticate or install network peers.
`inference_contract` v1 stays graph-only, with zero calls and zero spend.

`materialize` builds `org.ozma.inference-graph/1`. Models, accounts and pools
are keyed nodes. Offers are edges from a provider and system to a model,
account and pool. Provider and system IDs are opaque. `hops` can describe an
ordered operator-declared chain; it cannot attest to undisclosed downstream
substitutions. `publish(graph, expected=previous_revision)` replaces the
whole snapshot atomically; use `None` for creation. A change invalidates
outstanding previews. `snapshot(mesh)` is host-only. No secrets, URLs or
prompt bodies belong in graph IDs, policy or usage records.

```python
from ozma_sdk import inference_mesh as im

owner = im.Mesh('/private/inference.db')
graph = im.materialize(
    mesh='team', expires_ms=owner.clock()+60000,
    models={'local/chat': dict(context=65536, capabilities=['code'],
                               quality={'general':7000, 'design':6000}, source='fixture')},
    accounts={'lab':dict(window='2026-12', budget=50000, used=0,
                         token_limit=100000, tokens_used=0, concurrency=2)},
    pools={'gpu':dict(slots=2, busy=0, queue_ms=100, shadow_per_s=40)},
    offers={'east':dict(model='local/chat', account='lab', pool='gpu', system='east',
                        provider='local', local=True, input_rate=0, output_rate=0,
                        ttft_ms=300, tokens_s=40, switch_ms=0, disclosure='full', enabled=True)})
revision = owner.publish(graph, expected=None)
prefs = owner.preferences('team','alice',dict(locks={'design':'local/chat'},
    weights={'quality':5,'latency':2,'opportunity':3}, disclosure='summary'),expected=None)
# Callbacks below must be supplied by the authenticated host.
resolver = owner.bind('alice', authorize=authorize, permitted=permitted,
    classify_request=trusted_class, admit=admit, dispatch=dispatch, disclosure='full')
resource = resolver.resolve('inference:team','alice')
caps = resource.capabilities()
demand = dict(schema=im.REQUEST, revision=caps['revision'], preferences=caps['preferences'],
              id='job-17',task='design',input=1000,output=400,capabilities=['code'],
              deadline_ms=owner.clock()+30000)
preview = resource.read(demand)
# Only after host admission and any required confirmation:
result = resource.propose(demand)
```

Resolve on the server for each authenticated actor. Do not hand Python
objects or the database to untrusted callers. Expose only authorized RPCs.
`authorize(actor, identity, operation)` checks access. `permitted(actor,
mesh, offer_id, binding)` checks each target, including locality and egress.
`classify_request(actor, mesh, request_id)` reads a trusted task label; it is
mandatory for host locks. `classify(text, task=...)` is a bounded English
heuristic or supplied label, never an authorization check. Use a trusted
classification binding for user locks too when the caller can forge labels.
`admit(actor, mesh, offer_id, demand, selection)` must be a side-effect-free
literal-True check. It runs before reservation and again before dispatch.
Bind the actual prompt, model, account, token bounds, revision, deadline,
permissions and consent at the provider. Keep callbacks bounded; admission
and offer checks can run under the database lock.

`dispatch(actor, mesh, offer_id, binding, demand)` retrieves authorized
input by request ID and returns `id, offer, input, output, elapsed_ms, result`.
No automatic retries. `usage(mesh)` is a privileged audit read. For an
unknown outcome, supply a verified receipt without `result` to
`reconcile(mesh, actor, request_id, receipt)`. This never launches work.
Do not release capacity based on timeout alone. A provider must enforce
token ceilings; over-limit or invalid receipts need operator investigation.

## Preferences and estimates

Persist a replacement policy with `preferences(...,expected=prior_revision)`.
The preview and effect must reference that revision. `locks` maps any task
class to one exact model; `require` pins any of model, account, system, pool,
provider or offer. `prefer` gives each matching ID a one-weight bonus.
Hard limits include `local_only`, `min_speed`, `min_quality`, `max_cost`,
`max_latency`, `max_opportunity`, `max_contention`, `max_usage`. A call can
tighten saved constraints. The host may also lock tasks and enforce locality.
Use `disclosure` of `none`, `summary` or `full`. The least permissive of
caller, authority and offer wins; `require_disclosure` rejects a downgrade.
Summary exposes estimates and settled counts. Full includes the selected
binding, profile, declared hops, resource state, score and weights. None
omits routing metadata. Timing, inference text and probing can still reveal
information; this is field filtering, not anonymity. Restrict preview rights.

`input` and `output` are token ceilings. Reserve the ceiling of the sum of
token counts times rates divided by 1,000,000. Rates are microUSD per million
tokens; budget, cost, opportunity and usage charges are microUSD. Set explicit
zero rates only for known unmetered offers. Estimated latency (ms) = queue +
switch + first-token delay + ceiling(1000 × output / tokens_s). Opportunity
cost = service seconds excluding queue × `shadow_per_s`, rounded up. This is
not billed. Usage is the higher fraction of spend and token quota consumed;
contention is occupied slots / slots. Both use basis points. `busy`, `used`
and `tokens_used` are **external** baselines: exclude this owner's orders.
Use a new trusted window ID only on actual reset. Publish fresh observations
before expiry. `quality` is an explicit task fit from 0 to 10000.

Weights replace the defaults. Defaults: quality 5, cost and latency 2 each,
opportunity, contention and usage 1 each. Speed and locality are also
weightable. Quality and locality use basis points; usage and contention use
their complements. Speed utility is 10000 × speed / (100 + speed); remaining
cost and latency utilities are 10000 × 1000 / (1000 + value), rounded down.
These scales are initial policy choices, not benchmark results. Ties use
lexicographic offer ID. Preview is indicative; reservations re-rank against
current usage. Pin an offer if confirmation depends on it.

## Evaluation before rollout

Compare fixed default, cheapest eligible, highest-fit and weighted policies
on the same held-out tasks with repeated runs, stratified by task, system,
account, model version and queue pressure. Measure independently verified
success, all-attempt spend per success, p50/p95 TTFT and completion time,
budget refusals, missed deadlines, per-principal service and opportunity
lost. Report sampling uncertainty and unknown outcomes separately. Test
revocation, stale graphs, ambiguous receipts and redaction before canarying.
No live calibration or cross-host deployment is claimed by these tests.

## Capacity updates and calibration

An operator can add `overhead_ms` (integer 0–3,600,000, default zero) to
an offer for measured process or tool-loop overhead. It increases estimated
service time, including opportunity cost and deadline checks. It does not
change billing, token rates, first-token time or decode speed. Omit the field
to preserve existing graph revisions. Availability peers cannot set it.
Upgrade consumers before publishing a graph containing this optional field.

`inference_fabric.advertisement` signs a complete availability record using
the existing Delta ledger envelope. It accepts only offer enablement, decode
speed, first-token and switching times, pool occupancy and queue time.
`discover(owner, topology, peers, fetch, expected=revision)` pulls pinned
systems (`{system: (signer, public_key)}`) using a host callback, e.g.
`https_reader({system: url}, tls_context)`. Configure the TLS client identity
on the context. Endpoints are host inputs. No redirects are followed. Trigger
discovery on a peer event. Missing systems are disabled; invalid signatures,
expired snapshots and sequence rollback abort the update. The owner commits
sequence cursors and the graph together. It cannot enable an operator-disabled
offer. Static systems outside `peers` retain their declared bindings. Publish
to the receiving mesh's scope and do not share a pool across advertisers.

After a settled call, only the independent verifier calls
`observe(owner, mesh, principal, request, verified=..., evidence=..., first_ms=...)`.
Supply actual first-token time only for a single generation, never a tool loop.
`calibrate(owner, baseline, since_ms=...)` uses at most 10,000 recent matching
observations. It returns a candidate, never publishes. With at least ten
observations it combines prior quality (ten pseudo-observations) with the
verified fraction, and uses median measured TTFT and decode rate where
available. Always supply original priors and version model IDs on upgrades.
Missing evidence is excluded; compare the support counts with all orders.
`scarcity` maps pool IDs to queued value in microUSD, available seconds,
remaining and total allowance (`waiting_value`, `available_seconds`,
`remaining`, `allowance`). Added scarcity price is queued value per second
times (2 minus remaining fraction). This is an operator forecast heuristic.
Use `compare(graph, cases, policies)` for offline estimated policy comparisons;
each case starts independently with the same baseline and no new reservations.
Never infer unobserved task success from its estimates.
