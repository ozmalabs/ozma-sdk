# Draft core: security policy and data lifecycle

Security policy, provenance and lifecycle are graph resources. They govern
what Ozma can do and what it can read, create, retain or disclose in doing it.
This draft defines semantics for profiles that adopt it. It defines no new
wire format and makes no claim of runtime enforcement.

The [Control contract](control.md) defines the records, evaluation stages
and enforcement evidence shared by these policies.

## Security controls are protected resources

Give each control a scoped identity and immutable revisions. A control names
what it governs, the operation, eligible principals, conditions, its issuing
authority and its validity. A control can govern another control: who may see
it, propose a replacement, approve or activate one, revoke it, or recover its
administration. The same applies to grants, recovery rules, policy history
and audit evidence. A key reference neither contains the key nor grants its
use.

Evaluate mutations under currently effective, trusted policy. A candidate
MUST NOT authorize its own admission. Bind approval to the exact candidate
and base policy revision; if the base changes, re-evaluate before activation.
Commit the change at the owning authority against that base revision so two
concurrent edits cannot both pass against the old policy and silently replace
each other. Record the effective revisions used for the decision, subject to
the record's own disclosure and retention rules.

Graph references may be cyclic, but authorization dependencies for a decision
MUST resolve to independently established trust. A cycle, missing authority
or unsupported critical condition cannot establish a grant. A trusted
bootstrap root terminates evaluation. A valid policy can deliberately leave
no administrator; that is different from a broken authorization chain.

## Data scope, provenance and lifetime

Give each protected resource a scoped identity and bind each version to its
origin, policy and lifecycle. Specify its audience and distinguish viewing,
processing, retaining, exporting and delegating. Declare any enforced purpose,
destination or environment constraints. Permission to see a live view does
not imply permission to record it, send it to an interpreter or back it up.

Link sources, producing activities, actors or providers, and derived versions.
Attribution alone establishes neither accuracy nor authority. A thumbnail,
transcript, embedding or summary MUST respect applicable restrictions from
all its inputs. Without a separately authorized release or transformation
rule, derivation cannot broaden the audience or extend the permitted lifetime.
Identifiers, provenance links and audit receipts can themselves reveal protected
facts; they have their own disclosure and retention constraints.

Express lifetime as a time, an event such as session end, or both. Specify
obligations for memory, caches, logs, indexes, replicas, backups and exports.
A route that cannot satisfy a required bound is inadmissible. At expiry, stop
new access and terminate active uses that depend on the expired grant. Carry
out the declared disposal or inaccessibility obligations. Distinguish access
expired, disposal requested, and disposal verified. Prevent
restore or sync from reviving expired data using scoped tombstones or an
authoritative checkpoint where needed. Retain only the metadata policy permits
for that purpose.

### Deletion methods and provenance

A deletion duty declares the required outcome, affected versions and copy
classes, deadline, acceptable methods and evidence. Physical media destruction
is one method and applies only when required; it is not the default meaning of
deletion. Report logical removal, access or key-use revocation, cryptographic
erasure, and media sanitization with their actual scope. An access block or
reversible key disablement can satisfy a duty to end access, but MUST NOT be
reported as irreversible erasure. A scheduled key deletion is pending until
the provider confirms it has taken effect.

**Cryptographic erasure can satisfy a deletion duty when the policy permits
it.** Ciphertext may remain if the encryption and key isolation meet the
declared threat model and all usable decryption paths for the claimed copies
are irreversibly destroyed or revoked. Check the full key dependency chain:
key versions, wrapped keys, recovery and escrow copies, exports, replicas,
backups and cached or unwrapped keys. A provider's irreversible revocation
qualifies only if it prevents recovery or use of the relevant key material;
revoking a principal's key grant alone does not. Cover any plaintext or
independently encrypted derivatives separately. A shared key MUST NOT be
destroyed if doing so would breach another data resource's retention or
availability controls. If evidence cannot establish the required coverage,
record the result as partial or unverified at that scope.

Record deletion provenance as an attributable [enforcement receipt](control.md#records-and-scope).
Link the originating request or expiry event, authorizing decision and policy
revision, affected data versions and copy scope, method, actor or provider,
and the operation and verification times. For cryptographic erasure include
scoped key references and versions, the evidence for loss of decryption
paths, and known exceptions. Record independently released copies and any
missing evidence without claiming control over them. Keep key material and
deleted content out of the receipt; protect its identifiers, evidence and
retention under their own controls. The receipt must distinguish a provider
assertion from independent verification and must not itself recreate what
the disposal duty removed.

### Example: a private browser window

The owner limits a window to their local session until close or a maximum
elapsed lifetime, whichever comes first. A qualified route keeps frames,
titles and temporary surfaces within that scope. It excludes telemetry,
remote inference, persistent thumbnails, search and backup. Closing the
window ends access and starts any required cleanup. An “incognito” label
does not by itself prove those conditions; a renderer that requires cloud
processing or retains thumbnails is ineligible for this request.

## Lockout and recovery

The model MUST allow deliberately irrevocable restrictions, including no
remaining administrator or recovery path. Implementations MUST NOT silently
add a recovery principal, bypass a restriction, or grant access to data
because someone can recover policy administration. Recovery authority is
explicit, scoped, independently reachable and subject to its own controls.

Ordinary interactive edits SHOULD detect loss of the last usable administration
or recovery path before activation. Check effective permissions and practical
dependencies such as credentials, the policy store and enforcement reachability.
Block the ordinary edit by default when the last path would be lost or critical
recovery evidence is missing. Preview the effect and let the operator verify
a replacement before retiring the old path. Where intentional lockout is
permitted, require a distinct, explicitly authorized action with the irreversible
consequences shown before confirmation. A staged rollback needs its own
authority and cannot restore independently revoked or expired access.

## Integration with existing frameworks

An existing identity provider, policy engine, data catalogue or storage
system can remain authoritative for its part of a decision. An Ozma binding
identifies the external authority, native resource or policy revision,
operation and context being evaluated, and enforcement point. Record what
was checked, when it was checked, and the limits of the answer. Importing a
policy or copying a label does not make Ozma its authority or prove that a
provider enforces it.

Preserve native definitions or attributable references when mapping policy.
Declare which semantics translate exactly, which are partial, and which
remain opaque. Keep native rules at their enforcement point or consult the
authoritative evaluator when translation cannot preserve their meaning.
For example, preserve the difference between an explicit deny, an absent
grant, a rule that does not apply, and an evaluation failure. Carry any
required duties, such as redaction or restricted placement, into route
admission. If critical semantics, freshness or enforcement cannot be
established, the route MUST NOT be treated as authorized. An external allow
does not override a restriction from another applicable authority. Fallback
to another provider must preserve the same constraints.

Qualify mappings by role rather than claiming equivalence between frameworks:

| Role | Example integration | What Ozma preserves |
|---|---|---|
| Identity and federation | [OpenID Connect](https://openid.net/specs/openid-connect-core-1_0.html) | Verified issuer and subject; trusted claim-to-role mappings. Authentication is separate from grants on Ozma resources. |
| Authorization decisions | [OASIS XACML](https://docs.oasis-open.org/xacml/3.0/xacml-3.0-core-spec-os-en.html) or an existing policy decision service | Native decision and obligations, the context they apply to, and the enforcement point. Preserve the external engine's combining rules. |
| Data policy and lineage | [W3C ODRL](https://www.w3.org/TR/odrl-model/) and [W3C PROV](https://www.w3.org/TR/prov-dm/) | Scoped usage terms and duties, attributable lineage, and who owns those assertions. Metadata does not prove enforcement. |
| Retention and disposal | Existing storage retention, legal hold, records-management or key-management controls | Per-copy retention, accepted disposal methods and supporting evidence. If a hold requires continued recoverability, key destruction is not an alternative way to satisfy the deletion promise. |

## Trust providers and provenance

Mesh policy selects which providers can establish which claims for a purpose.
Retain the scoped subject and incarnation, original evidence source, interpreting
provider, evidence references, observation time, validity and revocation state.
Keep derived claims linked to their inputs: two providers quoting the same
inventory entry are not independent witnesses. Record the deciding policy,
decision time and unresolved conflicts. References may cross a disclosure
boundary without disclosing the raw evidence. An identity or ownership claim
does not by itself grant permission to commission or operate the resource.

## References (informative)

[W3C PROV-DM](https://www.w3.org/TR/prov-dm/) provides a vocabulary for
entities, activities, agents and derivation. [W3C ODRL 2.2](https://www.w3.org/TR/odrl-model/)
provides a model for permissions, prohibitions, duties and constraints.
[NIST SP 800-88 Rev. 2](https://csrc.nist.gov/pubs/sp/800/88/r2/final)
is a reference for cryptographic erase and evidence of media sanitization.
These inform representation; they do not define Ozma's authorization,
recovery or disposal enforcement.
## Trust providers and provenance

A mesh policy may draw on arbitrary trust providers. A household witness,
an asset register, a manufacturer attestation verifier and a prior pairing
record can each supply evidence. Preserve what each source can actually
establish: a manufacturer can attest device origin while the household
decides whether the device belongs here. Neither claim grants setup access.

For each assessment retain the scoped subject and incarnation, the precise
claim and purpose, the source of the original evidence, the provider that
interpreted it, evidence references, observation time and applicable validity
or revocation information. Derived assessments retain links to their inputs:
two providers quoting the same inventory entry are not independent witnesses.
The deciding mesh records the policy revision, decision time, evidence relied
on and unresolved contradictions. Missing, withheld, expired or unverifiable
evidence cannot silently become positive evidence. References may be disclosed
under a narrower aperture than the evidence itself.

Providers may have their own proof formats, scales and verification methods.
The policy selects which providers and claims it accepts for this purpose;
no universal score, mandatory issuer or automatic averaging is implied.
