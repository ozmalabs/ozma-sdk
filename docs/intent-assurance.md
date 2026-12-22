# Intent assurance

`ozma_sdk.intent_assurance.subject(contract)` identifies the implementation,
purpose, policy and constraints being reviewed. Use the same subject for
every observation and assessment. A changed candidate, rationale or assurance
floor invalidates prior credit. See `conformance/suites/python/test_intent_assurance.py`
for a complete contract and a same-model adversarial review.

The host authenticates the writer, grants, reviewer identities, independence
attributes and artifact references. Never accept these claims from the model
or a target repository. Supply the current clock, pause and delegation state,
eligible capabilities and durable repair count to `evaluate`. Keep its graph
private. It includes rationale, scope, evidence references and findings.

I0 requires the writer's check. I1 requires a different fresh reviewer. I2
also requires adversarial inspection and reproduction. I3 adds model diversity,
environment isolation and independent tests. I4 requires two such reviewers
with separate evidence and operational checks. I5 additionally requires
external reviewers. Current objections and uncertainty cannot be outvoted.
Review validity is `issued_ms <= now_ms < expires_ms`. Use canonical ASCII
principal and artifact IDs. Case variants count once; the host must resolve
other aliases and enforce its maximum review lifetime. A current authenticated observation can satisfy an
external requirement; missing external evidence goes to its owner.

Follow-ups retain the reason, capability and stable action ID. Reconcile unknown
effects first, revalidate expired observations, and escalate exhausted repairs.
Re-evaluate after each outcome. The host must fence actual effects, enforce
attempt budgets and check current leases and approvals at execution time.
This graph never issues leases, accepts work or authorizes publication.
