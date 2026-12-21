# SPDX-License-Identifier: MIT
"""Explicit, dependency-injected broker adapters for OzmaQueue.

This module deliberately imports no broker libraries and performs no network or
configuration work at import time. Supply already configured clients/channels.
The returned receive callbacks are intended to be invoked only after the
message has been durably admitted by OzmaQueue.
"""

import base64
import hashlib
import json
from typing import Callable, Optional, Tuple

Received = Tuple[bytes, str, Callable[[], None], Callable[[], None]]


def _require_message_id(message_id: str) -> str:
    if not isinstance(message_id, str) or not message_id:
        raise ValueError("message_id must be a non-empty string")
    return message_id


class RabbitMQAdapter:
    """RabbitMQ adapter around an injected pika BlockingChannel.

    The channel must already be connected and configured. Publisher confirms
    are enabled and publishes are mandatory and persistent. Consumers use
    manual acknowledgements; call the supplied ack/retry callback exactly once.
    """

    def __init__(self, channel, queue: str):
        if not queue:
            raise ValueError("queue must not be empty")
        self.channel = channel
        self.queue = queue
        channel.confirm_delivery()

    def publish(self, body: bytes, message_id: str) -> None:
        """Publish persistently, raising unless RabbitMQ confirms the message."""
        message_id = _require_message_id(message_id)
        if not isinstance(body, bytes):
            raise TypeError("body must be bytes")
        # pika's BlockingChannel.publish raises UnroutableError/NackError when
        # confirms fail. BlockingChannel can return None on success.
        confirmed = self.channel.basic_publish(
            exchange="",
            routing_key=self.queue,
            body=body,
            mandatory=True,
            properties=self._properties(message_id),
        )
        if confirmed is False:
            raise RuntimeError("RabbitMQ did not confirm publish")

    @staticmethod
    def _properties(message_id):
        # Keep pika optional at import; construct its BasicProperties lazily.
        import pika

        return pika.BasicProperties(
            delivery_mode=2,
            content_type="application/octet-stream",
            message_id=message_id,
        )

    def receive(self) -> Optional[Received]:
        """Return one delivery without acknowledging it, or None if empty."""
        method, properties, body = self.channel.basic_get(self.queue, auto_ack=False)
        if method is None:
            return None
        message_id = getattr(properties, "message_id", None)
        if not message_id:
            # A malformed delivery cannot be admitted; requeue it unchanged.
            self.channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
            raise ValueError("RabbitMQ delivery has no message ID")
        settled = [False]

        def ack():
            if not settled[0]:
                self.channel.basic_ack(delivery_tag=method.delivery_tag)
                settled[0] = True

        def retry():
            if not settled[0]:
                self.channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
                settled[0] = True

        return bytes(body), str(message_id), ack, retry


class KafkaAdapter:
    """Kafka adapter using injected kafka-python producer and consumer.

    Configure the consumer with enable_auto_commit=False. It is polled for at
    most one record; acknowledgements commit exactly that record's next offset,
    while retry seeks back to its offset and does not commit it.
    """

    def __init__(self, producer, consumer, topic: str):
        if not topic:
            raise ValueError("topic must not be empty")
        self.producer, self.consumer, self.topic = producer, consumer, topic
        if producer is not None and producer.config["acks"] not in (-1, "all"):
            raise ValueError("require acks=all")
        if consumer is not None and (
            consumer.config["enable_auto_commit"] or not consumer.config["group_id"]
        ):
            raise ValueError("manual group commits required")
        self._pending = None

    def publish(self, body: bytes, message_id: str) -> None:
        """Publish and wait for kafka-python's broker confirmation."""
        message_id = _require_message_id(message_id)
        if not isinstance(body, bytes):
            raise TypeError("body must be bytes")
        future = self.producer.send(
            self.topic,
            value=body,
            key=message_id.encode("utf-8"),
            headers=[("message_id", message_id.encode("utf-8"))],
        )
        future.get(timeout=30)

    def receive(self) -> Optional[Received]:
        """Poll one Kafka record, exposing explicit commit/retry callbacks."""
        if self._pending is not None:
            raise RuntimeError("settle the outstanding Kafka record first")
        batches = self.consumer.poll(timeout_ms=1000, max_records=1)
        found = next(
            ((tp, records[0]) for tp, records in batches.items() if records), None
        )
        if not found:
            return None
        tp, record = found
        self._pending = record
        try:
            if tp.topic != self.topic or not isinstance(record.value, bytes):
                raise ValueError("unexpected topic or tombstone")
            raw_id = dict(record.headers or ()).get("message_id")
            message_id = (
                raw_id.decode("utf-8")
                if raw_id
                else f"kafka:{tp.topic}:{tp.partition}:{record.offset}"
            )
        except Exception:
            self.consumer.seek(tp, record.offset)
            self._pending = None
            raise
        settled = [False]

        def ack():
            if settled[0]:
                return
            # kafka-python accepts explicit {TopicPartition: OffsetAndMetadata}.
            from kafka.structs import OffsetAndMetadata

            try:
                self.consumer.commit(
                    offsets={tp: OffsetAndMetadata(record.offset + 1, "", -1)}
                )
            except Exception:
                retry()
                raise
            settled[0] = True
            self._pending = None

        def retry():
            if not settled[0]:
                self.consumer.seek(tp, record.offset)
                settled[0] = True
                self._pending = None

        return bytes(record.value), message_id, ack, retry


class SQSAdapter:
    """SQS adapter around an injected boto3 client and an explicit queue URL.

    Binary bodies are represented as JSON containing base64 data and a stable
    ID, avoiding boto3's text-only message body restriction. Existing native
    text messages are also accepted on receive. FIFO queues may be supplied a
    fixed message group ID; no queue is created by this adapter.
    """

    _PREFIX = "ozmaqueue:v1:"

    def __init__(self, client, queue_url: str, message_group_id: Optional[str] = None):
        if not queue_url:
            raise ValueError("queue_url must not be empty")
        self.client, self.queue_url = client, queue_url
        self.message_group_id = message_group_id

    def publish(self, body: bytes, message_id: str) -> None:
        """Send an encoded payload and wait for SQS's successful response."""
        message_id = _require_message_id(message_id)
        if not isinstance(body, bytes):
            raise TypeError("body must be bytes")
        encoded = base64.b64encode(body).decode("ascii")
        request = {
            "QueueUrl": self.queue_url,
            "MessageBody": self._PREFIX
            + json.dumps(
                {"body": encoded, "message_id": message_id}, separators=(",", ":")
            ),
            "MessageAttributes": {
                "message_id": {"DataType": "String", "StringValue": message_id}
            },
        }
        if self.message_group_id is not None:
            request["MessageGroupId"] = self.message_group_id
            request["MessageDeduplicationId"] = hashlib.sha256(message_id.encode()).hexdigest()
        if len(request['MessageBody'].encode())+len(message_id.encode())+len('message_idString')>1048576:
            raise ValueError('encoded SQS message too large')
        response = self.client.send_message(**request)
        if not response or not response.get("MessageId"):
            raise RuntimeError("SQS did not confirm message acceptance")

    def receive(self) -> Optional[Received]:
        """Receive at most one SQS message; ack deletes and retry releases it."""
        response = self.client.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=0,
            MessageAttributeNames=["All"],
            AttributeNames=["All"],
        )
        messages = response.get("Messages", [])
        if not messages:
            return None
        message = messages[0]
        receipt = message["ReceiptHandle"]
        attributes = message.get("MessageAttributes", {})
        attr = attributes.get("message_id", {})
        message_id = attr.get("StringValue") or message.get("MessageId")
        raw = message.get("Body", "")
        if raw.startswith(self._PREFIX):
            payload = json.loads(raw[len(self._PREFIX) :])
            if attr.get('StringValue')!=payload['message_id']:raise ValueError('conflicting SQS identity')
            body = base64.b64decode(payload["body"], validate=True)
            message_id = payload["message_id"]
        else:
            # Native SQS text body remains useful for external producers.
            body = raw.encode("utf-8")
        if not message_id:
            self.client.change_message_visibility(
                QueueUrl=self.queue_url, ReceiptHandle=receipt, VisibilityTimeout=0
            )
            raise ValueError("SQS message has no message ID")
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

        return body, str(message_id), ack, retry
