import os
import uuid
import pytest
from ozma_sdk.ozmaqueue import OzmaQueue
from ozma_sdk.ozmaqueue_brokers import RabbitMQAdapter, KafkaAdapter, SQSAdapter


def test_lease(tmp_path):
    now = [1]
    q = OzmaQueue(tmp_path / "q", clock=lambda: now[0], max_attempts=2)
    mid = q.enqueue("out", b"abc")
    old = q.claim("out")
    assert q.claim("out") is None
    now[0] += 31000000000
    new = q.claim("out")
    with pytest.raises(ValueError):
        q.settle(old, success=True)
    q.settle(new, success=False)
    assert q.counts("out") == {"dead": 1}
    q.redrive("out", mid)
    q.settle(q.claim("out"), success=True)
    q.enqueue("out", b"abc", message_id=mid)
    assert q.claim("out") is None
    with pytest.raises(ValueError):
        q.enqueue("out", b"bad", message_id=mid)


def test_admit_without_automatic_effect(tmp_path):
    from ozma_sdk.delta_queue import WorkQueue

    now = [1]
    path = tmp_path / "q"
    q = OzmaQueue(path, clock=lambda: now[0])
    work = WorkQueue(path, clock=q.clock)
    q.enqueue("tasks", b"42", message_id="event")
    attempt = q.admit_action(
        "tasks", actor="reports", capability="render", validate=int
    )
    assert work.get(attempt)["status"] == "queued"
    item = work.claim("reports", 10)
    assert item["payload"]["input"] == 42
    work.start(attempt, item["token"])
    now[0] += 11
    assert work.claim("reports", 10) is None
    work.reconcile(attempt, {"observed": "previously completed"})
    assert work.get(attempt)["status"] == "finished"


def roundtrip(tmp_path, broker):
    q = OzmaQueue(tmp_path / "q")
    body = b"\xff\x00action"
    mid = q.enqueue("out", body)
    assert q.forward("out", broker) == mid
    for _ in range(15):
        if q.ingest("in", broker) == mid:
            break
    else:
        pytest.fail("missing message")
    item = q.claim("in")
    assert item.body == body and item.message_id == mid
    q.settle(item, success=True)
    assert not q.claim("in")


def test_lost_confirmation_and_ack(tmp_path):
    now=[1];q=OzmaQueue(tmp_path/'queue',clock=lambda:now[0]);events=[]
    class Bridge:
        def publish(self,body,identity):
            events.append((body,identity))
            if len(events)==1:raise TimeoutError()
        def receive(self):return (*events[0],self.ack,lambda:None)
        def ack(self):
            if len(events)==2:events.pop();raise TimeoutError()
    b=Bridge();q.enqueue('out',b'bytes',message_id='one')
    with pytest.raises(TimeoutError):q.forward('out',b)
    now[0]+=10**10;q.forward('out',b);assert events[0]==events[1]
    with pytest.raises(TimeoutError):q.ingest('in',b)
    assert q.ingest('in',b)=='one' and q.counts('in')=={'ready':1}

def test_sqs(tmp_path):
    moto = pytest.importorskip("moto")
    import boto3

    with moto.mock_aws():
        client = boto3.client("sqs", region_name="us-east-1")
        url = client.create_queue(QueueName="test")["QueueUrl"]
        adapter = SQSAdapter(client, url)
        roundtrip(tmp_path, adapter)
        client.send_message(QueueUrl=url, MessageBody="native")
        data, mid, ack, retry = adapter.receive()
        assert data == b"native"
        retry()
        assert adapter.receive()[1] == mid


@pytest.mark.skipif(
    not os.getenv("OZMA_RABBIT_PORT"), reason="requires disposable local RabbitMQ"
)
def test_rabbit(tmp_path):
    import pika

    with pika.BlockingConnection(
        pika.ConnectionParameters("127.0.0.1", int(os.environ["OZMA_RABBIT_PORT"]))
    ) as conn:
        channel = conn.channel()
        name = channel.queue_declare("", exclusive=True).method.queue
        roundtrip(tmp_path, RabbitMQAdapter(channel, name))


@pytest.mark.skipif(
    not os.getenv("OZMA_KAFKA_PORT"), reason="requires disposable local Kafka"
)
def test_kafka(tmp_path):
    from kafka import KafkaProducer, KafkaConsumer

    topic = "ozma" + uuid.uuid4().hex
    server = "127.0.0.1:" + os.environ["OZMA_KAFKA_PORT"]
    p = KafkaProducer(bootstrap_servers=server, acks="all", max_block_ms=15000)
    c = KafkaConsumer(
        topic,
        bootstrap_servers=server,
        group_id=topic,
        auto_offset_reset="earliest",
        enable_auto_commit=False,
    )
    try:
        roundtrip(tmp_path, KafkaAdapter(p, c, topic))
    finally:
        c.close()
        p.close()
