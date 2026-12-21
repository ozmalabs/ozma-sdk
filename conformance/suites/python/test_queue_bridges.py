import pytest
from ozma_sdk.ozmaqueue_brokers import Quarantine, SQSAdapter, RedisStreamsAdapter


class Redis:
    def __init__(self):
        self.calls = []

    def xgroup_create(self, *a, **k):
        pass

    def xadd(self, *a):
        self.calls.append(("add", a))
        return b"1-0"

    def xautoclaim(self, *a, **k):
        return ("0-0", [(b"1-0", {b"message_id": b"id", b"body": b"data"})], [])

    def xack(self, *a):
        self.calls.append(("ack", a))
        return 1


def test_quarantine_is_durable_and_bounded(tmp_path):
    q = Quarantine(str(tmp_path / "q.db"), 4)
    digest = q.store("bad", "source", b"data")
    assert len(digest) == 64
    with pytest.raises(ValueError):
        q.store("bad", "source", b"oversize")


def test_redis_stream_roundtrip_callbacks():
    r = Redis()
    a = RedisStreamsAdapter(r, "s", "g", "c")
    a.publish(b"data", "id")
    received = a.receive()
    assert received[:2] == (b"data", "id")
    received[2]()
    assert r.calls[-1][0] == "ack"


def test_sqs_invalid_envelope_quarantines_then_continues(tmp_path):
    class Client:
        def __init__(self):
            self.n = 0

        def receive_message(self, **kw):
            self.n += 1
            if self.n == 1:
                return {
                    "Messages": [
                        {
                            "ReceiptHandle": "1",
                            "MessageId": "m",
                            "Body": "ozmaqueue:v1:{bad",
                        }
                    ]
                }
            return {"Messages": []}

        def delete_message(self, **kw):
            pass

    c = Client()
    a = SQSAdapter(c, "url", quarantine=Quarantine(str(tmp_path / "q.db")))
    assert a.receive() is None
    assert c.n == 1


def test_kafka_malformed_quarantine_paths(tmp_path):
    pytest.importorskip("kafka")
    from dataclasses import dataclass
    from types import SimpleNamespace
    from ozma_sdk.ozmaqueue_brokers import KafkaAdapter

    @dataclass(frozen=True)
    class TopicPartition:
        topic: str
        partition: int

    class Consumer:
        config = {"enable_auto_commit": False, "group_id": "g"}

        def __init__(self, tp, r):
            self.tp, self.r, self.calls = tp, r, []

        def poll(self, **kw):
            return {self.tp: [self.r]}

        def seek(self, tp, offset):
            self.calls.append(("seek", tp, offset))

        def commit(self, offsets):
            self.calls.append(("commit", offsets))

    tp = TopicPartition("other", 0)
    r = SimpleNamespace(value=b"x", headers=[], offset=4)
    c = Consumer(tp, r)
    a = KafkaAdapter(None, c, "wanted", Quarantine(str(tmp_path / "bad.db")))
    with pytest.raises(ValueError):
        a.receive()
    assert c.calls == [("seek", tp, 4)]

    tp = TopicPartition("wanted", 2)
    r = SimpleNamespace(value=b"\xff", headers=[("message_id", b"\xff")], offset=8)
    c = Consumer(tp, r)
    a = KafkaAdapter(None, c, "wanted", Quarantine(str(tmp_path / "bad2.db")))
    assert a.receive() is None
    assert len(c.calls) == 1 and c.calls[0][0] == "commit"
    assert next(iter(c.calls[0][1].values())).offset == 9

    class Broken:
        def store(self, *args):
            raise OSError("disk full")

    c = Consumer(tp, r)
    a = KafkaAdapter(None, c, "wanted", Broken())
    with pytest.raises(OSError):
        a.receive()
    assert c.calls == [("seek", tp, 8)]
