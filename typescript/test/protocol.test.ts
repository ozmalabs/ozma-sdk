// SPDX-License-Identifier: MIT

import assert from "node:assert/strict";
import test from "node:test";
import {
  create,
  fromBinary,
  fromJson,
  toBinary,
  toJson,
} from "@bufbuild/protobuf";
import {
  EndReason,
  HelloSchema,
  ProtocolVersionSchema,
  SessionEndedSchema,
  SessionEventSchema,
  TransportCandidateKind,
  TransportCandidateSchema,
  TransportMode,
  TurnRelaySchema,
  WireFormat,
} from "../src/index.js";

test("Hello round-trips through protobuf and proto JSON", () => {
  const hello = create(HelloSchema, {
    sessionId: "session-1",
    token: "not-a-real-token",
    protocol: create(ProtocolVersionSchema, { major: 1, minor: 0 }),
    wireFormats: [WireFormat.PROTOBUF, WireFormat.JSON],
    capabilities: ["video", "audio"],
    clientId: "ts-test",
  });

  const decoded = fromBinary(HelloSchema, toBinary(HelloSchema, hello));
  assert.equal(decoded.sessionId, "session-1");
  assert.equal(decoded.protocol?.major, 1);
  assert.deepEqual(decoded.wireFormats, [WireFormat.PROTOBUF, WireFormat.JSON]);
  assert.deepEqual(decoded.capabilities, ["video", "audio"]);
  assert.equal(decoded.clientId, "ts-test");

  const json = toJson(HelloSchema, decoded);
  assert.equal(json.sessionId, "session-1");
  assert.deepEqual(json.wireFormats, ["WIRE_FORMAT_PROTOBUF", "WIRE_FORMAT_JSON"]);

  const fromJsonMessage = fromJson(HelloSchema, json);
  assert.deepEqual(toJson(HelloSchema, fromJsonMessage), json);
});

test("TransportCandidate carries a TURN relay and stable enum values", () => {
  assert.equal(TransportCandidateKind.RELAY, 3);
  assert.equal(TransportMode.RELAY, 7);

  const candidate = create(TransportCandidateSchema, {
    kind: TransportCandidateKind.RELAY,
    mode: TransportMode.RELAY,
    endpoint: "turn.ozma.example:3478",
    priority: 10,
    expiresAt: 1_800_000_000_000n,
    relay: create(TurnRelaySchema, {
      server: "turn:turn.ozma.example:3478",
      realm: "ozma",
      nonce: "nonce",
      username: "session-1",
      credential: "short-lived",
      transport: TransportMode.RELAY,
      ttlSeconds: 300n,
    }),
  });

  const decoded = fromBinary(
    TransportCandidateSchema,
    toBinary(TransportCandidateSchema, candidate),
  );
  assert.equal(decoded.kind, TransportCandidateKind.RELAY);
  assert.equal(decoded.mode, TransportMode.RELAY);
  assert.equal(decoded.relay?.server, "turn:turn.ozma.example:3478");
  assert.equal(decoded.relay?.ttlSeconds, 300n);

  const json = toJson(TransportCandidateSchema, decoded);
  assert.equal(json.kind, "TRANSPORT_CANDIDATE_KIND_RELAY");
  assert.equal(json.mode, "TRANSPORT_MODE_RELAY");
  assert.equal(json.expiresAt, "1800000000000");
  assert.deepEqual(json.relay, {
    server: "turn:turn.ozma.example:3478",
    realm: "ozma",
    nonce: "nonce",
    username: "session-1",
    credential: "short-lived",
    transport: "TRANSPORT_MODE_RELAY",
    ttlSeconds: "300",
  });

  const fromJsonMessage = fromJson(TransportCandidateSchema, json);
  assert.deepEqual(toJson(TransportCandidateSchema, fromJsonMessage), json);
});

test("SessionEnded event preserves the end reason through JSON", () => {
  assert.equal(EndReason.CLIENT_DISCONNECTED, 1);

  const event = create(SessionEventSchema, {
    event: {
      case: "sessionEnded",
      value: create(SessionEndedSchema, {
        sessionId: "session-1",
        reason: EndReason.CLIENT_DISCONNECTED,
      }),
    },
  });

  const json = toJson(SessionEventSchema, event);
  assert.deepEqual(json.sessionEnded, {
    sessionId: "session-1",
    reason: "END_REASON_CLIENT_DISCONNECTED",
  });

  const decoded = fromBinary(
    SessionEventSchema,
    toBinary(SessionEventSchema, event),
  );
  assert.equal(decoded.event.case, "sessionEnded");
  if (decoded.event.case !== "sessionEnded") {
    assert.fail("expected a sessionEnded oneof case");
  }
  assert.equal(decoded.event.value.reason, EndReason.CLIENT_DISCONNECTED);

  const fromJsonMessage = fromJson(SessionEventSchema, json);
  assert.deepEqual(toJson(SessionEventSchema, fromJsonMessage), json);
});
