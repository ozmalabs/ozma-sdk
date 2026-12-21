# SPDX-License-Identifier: MIT
"""Dependency-injected OzmaQueue broker adapters; broker dependencies are lazy."""

import base64
import hashlib
import json
import sqlite3
import threading
import asyncio
from typing import Callable, Tuple

Received = Tuple[bytes, str, Callable[[], None], Callable[[], None]]


class Quarantine:
    """Bounded, durable SQLite quarantine. A failed write never acknowledges."""

    def __init__(self, path, max_bytes=1048576):
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self.path, self.max_bytes = path, max_bytes
        with sqlite3.connect(path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS quarantine (digest TEXT PRIMARY KEY, diagnostic TEXT NOT NULL, provenance TEXT NOT NULL, payload BLOB NOT NULL)"
            )

    def store(self, diagnostic, provenance, payload):
        payload = bytes(payload)
        if len(payload) > self.max_bytes:
            raise ValueError("quarantine payload exceeds byte limit")
        digest = hashlib.sha256(
            diagnostic.encode() + b"\0" + provenance.encode() + b"\0" + payload
        ).hexdigest()
        with sqlite3.connect(self.path) as db:
            db.execute(
                "INSERT OR IGNORE INTO quarantine VALUES (?,?,?,?)",
                (digest, diagnostic, provenance, payload),
            )
        return digest


def _require_message_id(message_id):
    if not isinstance(message_id, str) or not message_id:
        raise ValueError("message_id must be a non-empty string")
    try:
        raw = message_id.encode("utf8")
    except UnicodeError as exc:
        raise ValueError("message_id must be valid UTF-8") from exc
    if len(raw) > 255 or b"\\0" in raw:
        raise ValueError("message_id must be 1..255 UTF-8 bytes without NUL")
    return message_id


class RabbitMQAdapter:
    def __init__(self, channel, queue, quarantine=None):
        if not queue:
            raise ValueError("queue must not be empty")
        self.channel, self.queue, self.quarantine = channel, queue, quarantine
        channel.confirm_delivery()

    def publish(self, body, message_id):
        message_id = _require_message_id(message_id)
        if not isinstance(body, bytes):
            raise TypeError("body must be bytes")
        import pika

        result = self.channel.basic_publish(
            exchange="",
            routing_key=self.queue,
            body=body,
            mandatory=True,
            properties=pika.BasicProperties(
                delivery_mode=2,
                content_type="application/octet-stream",
                message_id=message_id,
            ),
        )
        if result is False:
            raise RuntimeError("RabbitMQ did not confirm publish")

    def receive(self):
        method, props, body = self.channel.basic_get(self.queue, auto_ack=False)
        if method is None:
            return None
        tag = method.delivery_tag
        try:
            _require_message_id(getattr(props, "message_id", None))
        except ValueError:
            if self.quarantine is None:
                self.channel.basic_nack(delivery_tag=tag, requeue=True)
                raise
            self.quarantine.store(
                "invalid message_id", f"rabbit:{self.queue}:{tag}", body
            )
            self.channel.basic_ack(delivery_tag=tag)
            return None
        if not getattr(props, "message_id", None):
            if self.quarantine is None:
                self.channel.basic_nack(delivery_tag=tag, requeue=True)
                raise ValueError("RabbitMQ delivery has no message ID")
            self.quarantine.store(
                "missing message_id", f"rabbit:{self.queue}:{tag}", body
            )
            self.channel.basic_ack(delivery_tag=tag)
            return None
        settled = [False]

        def ack():
            if not settled[0]:
                self.channel.basic_ack(delivery_tag=tag)
                settled[0] = True

        def retry():
            if not settled[0]:
                self.channel.basic_nack(delivery_tag=tag, requeue=True)
                settled[0] = True

        return bytes(body), str(props.message_id), ack, retry


class KafkaAdapter:
    def __init__(self, producer, consumer, topic, quarantine=None):
        if not topic:
            raise ValueError("topic must not be empty")
        self.producer, self.consumer, self.topic, self.quarantine = (
            producer,
            consumer,
            topic,
            quarantine,
        )
        if producer is not None and producer.config["acks"] not in (-1, "all"):
            raise ValueError("require acks=all")
        if consumer is not None and (
            consumer.config["enable_auto_commit"] or not consumer.config["group_id"]
        ):
            raise ValueError("manual group commits required")
        self._pending = None

    def publish(self, body, message_id):
        if not isinstance(body, bytes):
            raise TypeError("body must be bytes")
        message_id = _require_message_id(message_id)
        self.producer.send(
            self.topic,
            value=body,
            key=message_id.encode(),
            headers=[("message_id", message_id.encode())],
        ).get(timeout=30)

    def receive(self):
        if self._pending is not None:
            raise RuntimeError("settle the outstanding Kafka record first")
        batches = self.consumer.poll(timeout_ms=1000, max_records=1)
        found = next(((tp, rs[0]) for tp, rs in batches.items() if rs), None)
        if not found:
            return None
        tp, r = found
        self._pending = r
        if tp.topic != self.topic:
            self.consumer.seek(tp, r.offset)
            self._pending = None
            raise ValueError("unexpected Kafka topic")
        settled = [False]

        def retry():
            if not settled[0]:
                self.consumer.seek(tp, r.offset)
                settled[0] = True
                self._pending = None

        def ack():
            if settled[0]:
                return
            from kafka.structs import OffsetAndMetadata

            try:
                self.consumer.commit(
                    offsets={tp: OffsetAndMetadata(r.offset + 1, "", -1)}
                )
            except Exception:
                retry()
                raise
            settled[0] = True
            self._pending = None

        try:
            if not isinstance(r.value, bytes):
                raise ValueError("Kafka tombstone")
            headers = dict(r.headers or ())
            raw = headers.get("message_id")
            if raw is not None and (not isinstance(raw, bytes) or not raw):
                raise ValueError("invalid Kafka message_id header")
            mid = _require_message_id(
                raw.decode("utf8")
                if raw
                else f"kafka:{tp.topic}:{tp.partition}:{r.offset}"
            )
        except Exception as exc:
            if self.quarantine is None:
                retry()
                raise
            try:
                self.quarantine.store(
                    str(exc),
                    f"kafka:{tp.topic}:{tp.partition}:{r.offset}",
                    r.value or b"",
                )
            except Exception:
                retry()
                raise
            ack()
            return None
        return r.value, mid, ack, retry


class SQSAdapter:
    _PREFIX = "ozmaqueue:v1:"

    def __init__(self, client, queue_url, message_group_id=None, quarantine=None):
        if not queue_url:
            raise ValueError("queue_url must not be empty")
        self.client, self.queue_url, self.message_group_id, self.quarantine = (
            client,
            queue_url,
            message_group_id,
            quarantine,
        )

    def publish(self, body, message_id):
        if not isinstance(body, bytes):
            raise TypeError("body must be bytes")
        mid = _require_message_id(message_id)
        encoded = base64.b64encode(body).decode()
        req = {
            "QueueUrl": self.queue_url,
            "MessageBody": self._PREFIX
            + json.dumps({"body": encoded, "message_id": mid}, separators=(",", ":")),
            "MessageAttributes": {
                "message_id": {"DataType": "String", "StringValue": mid}
            },
        }
        if self.message_group_id is not None:
            req.update(
                MessageGroupId=self.message_group_id,
                MessageDeduplicationId=hashlib.sha256(mid.encode()).hexdigest(),
            )
        if len(req["MessageBody"].encode()) + len(mid.encode()) + 16 > 1048576:
            raise ValueError("encoded SQS message too large")
        if not self.client.send_message(**req).get("MessageId"):
            raise RuntimeError("SQS did not confirm message acceptance")

    def receive(self):
        msgs = self.client.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=0,
            MessageAttributeNames=["All"],
            AttributeNames=["All"],
        ).get("Messages", [])
        if not msgs:
            return None
        m = msgs[0]
        receipt = m["ReceiptHandle"]
        attr = m.get("MessageAttributes", {}).get("message_id", {}).get("StringValue")
        raw = m.get("Body", "")
        try:
            if raw.startswith(self._PREFIX):
                p = json.loads(raw[len(self._PREFIX) :])
                mid = p["message_id"]
                if attr != mid:
                    raise ValueError("SQS attribute does not match envelope identity")
                mid = _require_message_id(mid)
                body = base64.b64decode(p["body"], validate=True)
            else:
                body = raw.encode()
                mid = attr or m.get("MessageId")
            mid = _require_message_id(mid)
        except Exception as exc:
            if self.quarantine is None:
                self.client.change_message_visibility(
                    QueueUrl=self.queue_url, ReceiptHandle=receipt, VisibilityTimeout=0
                )
                raise
            self.quarantine.store(
                str(exc), f"sqs:{self.queue_url}:{m.get('MessageId', '')}", raw.encode()
            )
            self.client.delete_message(QueueUrl=self.queue_url, ReceiptHandle=receipt)
            return None
        settled = [False]

        def ack():
            if not settled[0]:
                self.client.delete_message(
                    QueueUrl=self.queue_url, ReceiptHandle=receipt
                )
                settled[0] = True

        def retry():
            if not settled[0]:
                self.client.change_message_visibility(
                    QueueUrl=self.queue_url, ReceiptHandle=receipt, VisibilityTimeout=0
                )
                settled[0] = True

        return body, str(mid), ack, retry


class RedisStreamsAdapter:
    """Redis Streams consumer-group adapter; requires an injected redis-py client."""

    def __init__(self, client, stream, group, consumer, claim_idle_ms=60000):
        if not all((stream, group, consumer)):
            raise ValueError("stream, group and consumer required")
        self.client, self.stream, self.group, self.consumer, self.claim_idle_ms = (
            client,
            stream,
            group,
            consumer,
            claim_idle_ms,
        )

    def publish(self, body, message_id):
        mid = _require_message_id(message_id)
        if not self.client.xadd(self.stream, {"message_id": mid, "body": body}):
            raise RuntimeError("Redis did not confirm publish")

    def receive(self):
        claimed = self.client.xautoclaim(
            self.stream,
            self.group,
            self.consumer,
            self.claim_idle_ms,
            getattr(self, "_cursor", "0-0"),
            count=1,
        )
        if claimed:
            self._cursor = claimed[0]
        entries = claimed[1] if claimed and len(claimed) > 1 else []
        if not entries:
            result = self.client.xreadgroup(
                self.group, self.consumer, {self.stream: ">"}, count=1, block=1
            )
            entries = result[0][1] if result else []
        if not entries:
            return None
        ident, fields = entries[0]
        mid = fields.get(b"message_id", fields.get("message_id"))
        body = fields.get(b"body", fields.get("body"))
        if mid is None or body is None:
            raise ValueError("invalid Redis stream entry")
        mid = mid.decode() if isinstance(mid, bytes) else str(mid)
        body = body.encode() if isinstance(body, str) else body
        done = [False]

        def ack():
            if not done[0]:
                if self.client.xack(self.stream, self.group, ident) != 1:
                    raise RuntimeError("Redis did not acknowledge stream entry")
                done[0] = True

        def retry():
            pass

        return body, mid, ack, retry


class NATSJetStreamAdapter:
    """Synchronous facade over an injected connected nats-py async client."""

    def __init__(self, client, subject, durable, loop=None):
        if not subject or not durable:
            raise ValueError("subject and durable required")
        if loop is None or not loop.is_running():
            raise ValueError("an explicitly supplied running event loop is required")
        if getattr(client, "_loop", loop) is not loop:
            raise ValueError("client must use the supplied event loop")
        self.client, self.subject, self.durable = client, subject, durable
        self.loop = loop
        self.js = client.jetstream()
        self.sub = None

    def _run(self, coro):
        if not self.loop.is_running() or threading.get_ident() == getattr(
            self.loop, "_thread_id", None
        ):
            coro.close()
            raise RuntimeError("event loop must run in another thread")
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout=5)

    def publish(self, body, message_id):
        mid = _require_message_id(message_id)
        self._run(
            self.js.publish(
                self.subject, body, headers={"Nats-Msg-Id": mid, "Ozma-Message-Id": mid}
            )
        )

    def receive(self):
        if self.sub is None:
            self.sub = self._run(
                self.js.pull_subscribe(self.subject, durable=self.durable)
            )
        try:
            msgs = self._run(self.sub.fetch(1, timeout=1))
        except TimeoutError:
            return None
        if not msgs:
            return None
        m = msgs[0]
        mid = m.headers.get("Ozma-Message-Id") if m.headers else None
        if not mid:
            raise ValueError("JetStream message missing identity")
        return m.data, mid, lambda: self._run(m.ack_sync()), lambda: self._run(m.nak())
