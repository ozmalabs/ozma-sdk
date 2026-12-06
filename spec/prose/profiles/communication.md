# Draft profile: messaging, calls and bridges

**Status: draft.** Messaging and calls are communication resources in the
graph. This profile composes [intent](../core/reference.md),
[attention](../core/attention.md), [Control](../core/control.md) and
[transport](transport-graph.md). It defines semantics and interoperability
boundaries, without mandating a provider, wire encoding or runtime backend.

“Tell Sam I’m running late”, “Call Sam”, and “Bring Sam into this call” are
different intents. A notification may invite someone to a conversation; it
does not establish the conversation or admit a participant. A message can
be read later without a live session. A call can carry live voice, video or
screen sharing, with each track independently admitted.

## Graph resources

| Resource | Minimum model |
|---|---|
| **Conversation and membership** | Scoped conversation identity; membership, roles, authority and revision; external account/room bindings where used. Joining, inviting, reading history, sending, moderating and exporting are separate operations. An ad hoc direct conversation and an established room can use the same model. |
| **Message and revision** | Scoped message identity and conversation; attributable sender, payload or protected references, reply/thread relations, attachments, edit/redaction history where permitted, and delivery evidence. Reactions, receipts and presence are independently scoped disclosures. |
| **Call and participant leg** | Scoped session identity; invitations, participants and each endpoint/transport binding. Track offered, ringing, accepted, active, declined, missed, failed and ended as applicable to each leg. Hold, transfer, merge and reconnect have explicit scope and admission. |
| **Track or media projection** | Source, permitted recipients and direction, requested content and capabilities, and scope/lifetime. Audio, camera, screen share, captions, recording, transcription and interpretation can each have different controls. |
| **Bridge and mapping** | Owning authority, source and destination bindings, direction, supported operations and data types, identity and membership mapping, transformation, enforcement and trust boundaries, retention and failure behaviour. Preserve native identifiers and scoped correlation with Ozma records. |

Authenticated accounts and addresses are scoped to a provider and its
tenant. A phone number, display name or handle is not sufficient to merge
identities or grant permissions in a different domain. A bridge can retain
a native sender, speak as a bot or relay, or act under explicit delegation;
the presentation and audit record must distinguish which occurred. Unknown
senders do not become the mesh owner.

## Adapter admission and recovery

Verify provider delivery according to the provider's contract, including
installation or tenant binding and freshness where applicable. Separately
map the authenticated actor, session and conversation. A verified provider
signature does not authorize the sender to run an Ozma action. Durable
acceptance, if claimed, requires a recoverable inbox or equivalent receipt;
a webhook response saying “received” does not prove that. Retain only the
identifiers, deadlines and evidence permitted for deduplication, retry and
conversation correlation; message history is not required for every bridge.

On reconnect, establish fresh membership and authority where required
before draining queued messages or resuming media. Fetching history or
importing a backlog is separately admitted; it is not the same operation as
observing new messages. Expired or revoked permissions do not revive when
the provider retries a delivery.

## Messaging and live calls

- **Messages:** route text, media, attachments and supported structured
  content as authorized. Use stable operation IDs for retries and preserve
  reply relationships across providers that can represent them. Separate
  accepted by Ozma, accepted by provider, delivered, and explicit read
  evidence. Edits, redactions and deletion propagate only within the
  verified capability and authority of each destination. A redacted source
  does not prove deletion of independent copies.
- **Calls:** evaluate reachability and announce an invitation using the
  recipient's attention policy. Ringing or accepting an invite does not
  itself enable microphone, camera or screen capture. Check capture,
  participation and per-track audience at the relevant endpoints. Track
  signaling success separately from negotiated media and actual reception.
  For transfers, additions and handoffs, recheck changed participants,
  receivers and available tracks before sending media. Preserve effects
  such as a failed transfer without silently widening the audience.
- **Derived outputs:** voicemail, transcripts, captions, summaries and
  recordings are separately governed, including their storage and disclosure.
  Bridging media to someone does not grant either provider authority to keep
  it or use an external interpreter. Where recording notices or participant
  consent are required, qualify those before capture and re-evaluate on join
  or transfer. Ending a call stops dependent live access; retained results
  follow their own obligations.

## Bridge contract

1. **Declare the mapping.** Bridge only selected conversations, participants,
   events or tracks. Identify whether it terminates signaling, transports
   ciphertext, decrypts, decodes, transcodes, mixes, stores or forwards
   metadata. Record what semantics round-trip, what is degraded, and what is
   unsupported. Text-only is a valid narrower outcome only if the intent
   permits it.
2. **Admit both sides.** Validate source, destination and membership under
   their native controls and Ozma's applicable apertures. Re-evaluate on
   membership change, revocation or authority expiry. A routing fallback
   cannot substitute a wider room, additional recipient, weaker protection,
   or longer retention. Disclosing message excerpts, caller ID, subject
   lines or call times can require separate permission.
3. **Respect encryption topology.** An encrypted transport on both legs
   does not create end-to-end encryption across a plaintext bridge. Name
   where keys and plaintext are available, including gateways, mixers,
   interpreters and media providers. If a requirement excludes a decrypting
   intermediary or copying to another domain, reject that bridge. A relay
   that only sees ciphertext has a different trust role.
4. **Correlate without loops or impersonation.** Keep source event and native
   message/leg IDs, bridge mapping revision and direction. Deduplicate
   retries, detect bridge echoes, and bound resends. Record partial results
   when one destination succeeds. An ambiguous provider response does not
   authorize blind redial, repost or repeat of an action.

A chat message, speech utterance or callback can propose an intent. Its
sender, thread or call context is evidence, not authority. Admission checks
for any action remain independent of the communication grant.

## Informative interoperability references

- [Matrix Client-Server API](https://spec.matrix.org/latest/client-server-api/)
  and [Application Service API](https://spec.matrix.org/latest/application-service-api/):
  rooms, event history, and explicit bridge/application-service boundaries.
- [SIP (RFC 3261)](https://www.rfc-editor.org/rfc/rfc3261.html) and
  [WebRTC](https://www.w3.org/TR/webrtc/): signaling/leg interoperability and
  real-time media building blocks. A SIP/PSTN gateway is a separate trust and
  capability boundary. Public telephony provider obligations are outside this
  profile and require separate qualification.
- [XMPP Jingle](https://xmpp.org/extensions/xep-0166.html) and
  [SIP REFER](https://www.rfc-editor.org/rfc/rfc3515.html): separate session
  negotiation, individual legs and transfer outcomes. A transfer request
  being accepted is not evidence that the receiving leg became active.
- [SFrame (RFC 9605)](https://www.rfc-editor.org/rfc/rfc9605.html): media
  encryption that can keep frames opaque to a forwarding intermediary, which
  differs from mixing, transcription or transcoding in plaintext.
- [MLS (RFC 9420)](https://www.rfc-editor.org/rfc/rfc9420.html): a reference
  for evolving group key state; where required, membership removal must
  affect future key access. No key rotation recalls previous disclosure.

## Initial acceptance cases

- Forward an authorized reply between two linked conversations. A retry or
  reverse bridge echo does not create a second message. Report if the other
  provider cannot represent the thread or confirm deletion.
- Reject a mapping from a private conversation to a wider room. If a member
  changes mid-call, re-evaluate before exposing tracks or retained history.
- Bridge an allowed audio-only call to a SIP endpoint. Show the gateway
  trust boundary and separately verify media; reject it if end-to-end
  protection or video was required and cannot be delivered.
- Admit live speech for a recipient but refuse ungranted recording and
  outside transcription. A command spoken on the call cannot act solely
  because its speaker was admitted to the call.
- Transfer or hand off a call without replaying its invitation or exposing
  media to an unadmitted endpoint. Preserve the existing leg if a proposed
  replacement fails and that leg remains authorized and available.
