import asyncio
import os
import uuid

import pytest

from ozma_sdk.ozmaqueue_brokers import NATSJetStreamAdapter, RedisStreamsAdapter


def test_redis_stream_roundtrip_and_idle():
    port = os.getenv("OZMA_REDIS_PORT")
    if not port:
        pytest.skip("set OZMA_REDIS_PORT to run Redis integration test")
    redis = pytest.importorskip("redis")
    client = redis.Redis(host="127.0.0.1", port=int(port), decode_responses=False)
    suffix = uuid.uuid4().hex
    stream, group = f"ozma:{suffix}", f"group:{suffix}"
    client.xgroup_create(stream, group, id="0-0", mkstream=True)
    adapter = RedisStreamsAdapter(client, stream, group, "conformance")
    try:
        payload = b"\x00binary\xff"
        adapter.publish(payload, "redis-id")
        received = adapter.receive()
        assert received[:2] == (payload, "redis-id")
        received[2]()
        assert adapter.receive() is None
    finally:
        client.delete(stream)
        client.close()


def test_nats_jetstream_roundtrip_and_idle():
    port = os.getenv("OZMA_NATS_PORT")
    if not port:
        pytest.skip("set OZMA_NATS_PORT to run NATS integration test")
    nats = pytest.importorskip("nats")

    async def main():
        nc = await nats.connect(servers=[f"nats://127.0.0.1:{port}"])
        try:
            js = nc.jetstream()
            suffix = uuid.uuid4().hex
            subject, durable = f"ozma.{suffix}", f"ozma-{suffix}"
            await js.add_stream(name=f"OZMA_{suffix}", subjects=[subject])

            def roundtrip_sync(adapter):
                payload = b"\x00binary\xff"
                adapter.publish(payload, "nats-id")
                received = adapter.receive()
                assert received[:2] == (payload, "nats-id")
                received[2]()
                assert adapter.receive() is None

            adapter = NATSJetStreamAdapter(
                nc, subject, durable, loop=asyncio.get_running_loop()
            )
            await asyncio.to_thread(roundtrip_sync, adapter)
        finally:
            await nc.close()

    asyncio.run(main())
