# OzmaQueue: transport and noninteractive actions

## Research decision

Use SQLite locally for an inbox, transactional outbox and leased byte transport.
Bridge to existing brokers for distribution. Keep execution decisions in a
separate durable work record. A confirmed publication, acknowledged delivery,
started attempt and observed effect are four distinct facts.

| System | Evidence and design implication |
|---|---|
| [RabbitMQ](https://www.rabbitmq.com/docs/confirms) | Publisher confirms are independent of consumer acks. Require mandatory routing, persistent messages, operator-provisioned durable queues and a [dead-letter policy](https://www.rabbitmq.com/docs/dlx). |
| [Kafka](https://kafka.apache.org/41/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html) | Commit the next offset for the actual partition only after local admission. Keys can repeat. Kafka transactions do not cover arbitrary external effects. |
| [SQS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html) | Visibility is temporary; delete with the current receipt handle. [FIFO deduplication](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/FIFO-queues-exactly-once-processing.html) lasts five minutes. Retain longer-lived logical IDs. |
| [NATS JetStream](https://docs.nats.io/nats-concepts/jetstream/consumers) | Lightweight candidate for distributed hosts. Explicit acks, progress, backoff and delivery limits; capture exhausted deliveries separately. |
| [Redis Streams](https://redis.io/docs/latest/commands/xautoclaim/) | Pending-entry recovery suits existing Redis deployments; an idle claim cannot stop the original worker. Plan stream retention and persistence separately. |
| [Temporal](https://docs.temporal.io/activity-definition) | Prefer an established orchestrator for durable multi-step workflows, compensation and timers. Activities still require idempotency. |
| [Celery](https://docs.celeryq.dev/en/stable/userguide/tasks.html) | Optional Python worker integration. Acknowledgement timing and worker-loss exceptions are deployment decisions. |
| [Cloud Tasks](https://docs.cloud.google.com/tasks/docs/common-pitfalls) | Managed HTTP dispatch can repeat a task. Separate dispatch identity from execution authority. |

## Implemented experimental contract

```python
from ozma_sdk.ozmaqueue import OzmaQueue
from ozma_sdk.ozmaqueue_brokers import RabbitMQAdapter, KafkaAdapter, SQSAdapter

q = OzmaQueue('local.sqlite')
q.enqueue('reports.out', b'42', message_id='request-42')
# Inject operator-configured clients. Provision separate inbound and outbound routes.
q.forward('reports.out', RabbitMQAdapter(channel, 'reports'))
q.ingest('reports.in', KafkaAdapter(None, manual_consumer, 'report-input'))
q.ingest('cloud.in', SQSAdapter(sqs_client, queue_url))
attempt = q.admit_action('reports.in', actor='reports', capability='render', validate=int)
```

Each call transfers at most one item. All three adapters support both directions.
Install pika 1.x, kafka-python (tested 3.0.13), or boto3 as needed. Kafka
requires a dedicated manual-commit group consumer, and a producer with acks=all.
Use bytes without serializers. RabbitMQ requires stable message_id. Kafka uses
the message_id header or topic/partition/offset. SQS uses an ozmaqueue:v1:
base64 JSON envelope and message_id attribute, accepts native text and falls
back to the service MessageId. FIFO uses a group and hashed deduplication ID.
Keep each inbound channel scoped to one trusted source, tenant and route.
Never wire a route back into itself. Configure transport encryption and access
externally. No broker, topology or credentials are provisioned by the library.

`enqueue(..., db=connection)` joins the caller's active local transaction.
Delivery state writes add a point to OzmaDelta and an event to `delivery.state`
atomically. This is a notification channel. It conveys no execution grant.
Duplicate (channel, id) with the same bytes is idempotent; different bytes
conflict. A late lease token cannot settle a newer delivery. Five attempts by
default; exhausted deliveries become dead and support explicit redrive.
Bodies are removed on success, identity tombstones remain. Publication timeouts
can lead to duplicate delivery. Acknowledge incoming messages after commit.

`admit_action` passes validated input and a host-selected actor and capability
to `delta_queue.WorkQueue`. Repeated admission uses a deterministic attempt ID.
The caller must authenticate the source and recheck current authority before
`start`. Only expired pre-start claims are automatically reclaimable. Expired
running work requires `reconcile` with actual effect evidence. Never perform
an irreversible action directly inside a transport claim. No default executor.

## Managed, resumable work

For a download, use a dedicated local channel and checkpoint only after the
corresponding bytes are durable. `progress` renews the lease and persists
monotone completed units, optional total and a JSON restart checkpoint. The
checkpoint is limited to 64 KiB of encoded JSON; use a stable target identity
and source validator. Verify the partial file and remote version on resume.
Never put credentials in checkpoints. `inspect` omits bodies, tokens and
checkpoint data. Pausing dispatch and stopping a running worker are separate.

```python
item = q.claim('downloads')
if item:
    # Continue from item.completed and item.checkpoint using a fenced writer.
    keep_going = q.progress(item, 4096, total=8192, checkpoint={'etag':'v1'})
    # On False stop immediately; the queue already released the lease.
```

`pause(channel)` blocks new claims; `pause(channel, id)` holds one item.
Resume each independently. An active worker acknowledges a pause by calling
`progress` at a safe boundary. Waiting-only `reorder` takes a permutation of
the complete observed ready list. `interrupt=True` instead takes all active
and waiting IDs, preserving the number of occupied slots and requesting yield
from workers displaced by eligible items. A subsequent interrupting reorder
can withdraw a pending request. Example with A running and B waiting:

```python
q.reorder('downloads', ['B','A'], expected=['A','B'], interrupt=True)
```

Manual order persists; delayed and held items are skipped. A yield preserves
progress and retry budget. The old token is fenced; a resumed worker gets a
new one. This is cooperative; there is no process kill or remote broker recall.
An in-flight operation may finish first. Expired leases permit replay on these
channels. Reserve this model for resumable/idempotent work. Keep irreversible
effects in the separate fenced WorkQueue and reconcile ambiguous completion.

## Promotion gates

Before general unattended effects, require a versioned operation registry,
stable logical action IDs across routes, request digests, grant generation and
resource preconditions, cancellation, lease renewal, deadlines and immutable
receipts. Deny unregistered commands. Classify read-only, transactional,
provider-idempotent and ambiguous operations; reconcile uncertainty before
retrying. Define schedule overlap, missed runs and lifetime retry budgets.
Require quarantine for malformed deliveries, bounds on backlog and retention,
redrive authorization, backup replay tests, rebalance and failover tests.
Current queues need operator monitoring and draining; dead messages and
deduplication rows have no automatic retention policy. No exactly-once effect
guarantee. JetStream, Redis and workflow engines above are research candidates.

Run `conformance/suites/python/test_ozmaqueue.py` with disposable local broker
ports `OZMA_RABBIT_PORT` and `OZMA_KAFKA_PORT` and optional moto[sqs]. The
Kafka test creates a new topic. The SQS qualification uses an emulator.
