# OzmaDelta · residual tolerance (Rust, experimental)

`ozma_delta::residual` evaluates reconstructions for one consumer at one instant. It has no durable effects. Strict patches, ledger identity, authorization, and fidelity schedule declarations retain their existing semantics. Do not use approximate output as proof of a successful exact edit.

The host binds `Subject` to a scope, intended revision and a versioned distance metric with fixed units and aggregation. The provider produces `Candidate` values against that target. A different predictor may increase the residual without changing the target. An obsolete target requires new evidence. The provider must also check shape, format, prediction availability and prerequisites; the selector does not inspect the action payload.

`remaining(target, reconstructed)` returns a signed integer correction. A domain adapter supplies a nonnegative distance over its data, such as maximum absolute sample error. `Exact` (default) requires verified identity. `AtMost(n)` also accepts a measurement or conservative upper bound within `n`. A zero score under a lossy metric can hide differences. Unknown error never qualifies. Evidence is caller-supplied; use a trusted provider.

`Request::assess` checks a candidate and reports a rejection reason. `choose` minimizes total bytes within the tolerance, breaking ties by smaller error, shorter duration, then input order. Supply a zero-byte keep option explicitly when reuse is legal. Costs cover all remaining work from the same starting state, including prerequisite changes. `deadline_us` is exclusive on the caller's monotonic clock. `None` means no feasible option; it never authorizes silently relaxing the consumer's limits. Recheck at application time and regenerate evidence after state changes.

The sensor fixture uses a 2 millikelvin error. A preview accepts it for free. A tighter consumer can spend two bytes to refine it or eight to replace it if replacement finishes sooner. Run `cargo test --locked -p ozma-delta` in `rust/`. This API is local to Rust; no new negotiated wire fields or implicit SDK defaults for existing consumers.

## Composing dependent changes

`residual::graph::compose` evaluates a caller-supplied topological schedule. Each step names its intended output. All steps use one metric. The last step supplies the candidate subject, and the returned action contains the error trace in schedule order. Retain the schedule alongside this trace for execution. Compare alternatives using `Request::choose`.

| Transfer | Required provider guarantee |
|---|---|
| `Observed(e)` | Evidence covers the actual output including all inherited effects. A fresh observation can resolve unknown upstream error. |
| `Max { local }` | Output error is at most the largest input error plus local error against ideal inputs. Example: disjoint tiles under maximum absolute error. |
| `Sum { local }` | Output error is at most the sum of the input errors plus local error. Example: addition of two approximate signals. |

Only propagate identity when the operation preserves identity with identical inputs and has no local discrepancy. Bounds do not assume independent errors or cancellation. Unknown and overflowing errors propagate as unknown. For an amplifying filter or an unsupported metric, supply independently justified whole-output evidence or mark it unknown. Do not use the unit-gain rules without justification.

Bytes and serial duration are incremental per step. A shared step is charged once even when its error reaches the output along several paths. Reject cost overflow, mixed metrics, blank identities, repeated or non-earlier parent indices and work disconnected from the final output. The caller validates domain-specific dependencies and schedules shared work only when it really can be reused.
