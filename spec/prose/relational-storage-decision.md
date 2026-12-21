# Storage decision: typed relationships over provider-neutral data

Default to SQLite for embedded relational state with one admitted writer
authority and PostgreSQL as the reference concurrent server implementation.
Use indexed typed edges as OzmaDS's shared relationship model. Keep graph
engines available as specialized providers. This is a design selection, not
a change to the deployed OzmaOS static Core store.

OzmaDS distinguishes foreign keys, provenance, directory membership and
dependencies. Represent them with scope, identity, type, validity, status,
source revision and bidirectional indexes. Preserve nullability, composite
uniqueness, referential integrity and transactional updates in relational
providers. Enable [foreign keys](https://sqlite.org/foreignkeys.html) per
connection. Use bounded [recursive CTEs](https://sqlite.org/lang_with.html)
or materialized graph projections with explicit source watermarks. Do not
share [WAL](https://sqlite.org/wal.html) files over network mounts. Use
[PostgreSQL MVCC](https://www.postgresql.org/docs/current/mvcc-intro.html)
for multi-writer services. Compare [quantified graph paths](https://neo4j.com/docs/cypher-manual/current/patterns/variable-length-patterns/)
on actual traversal workloads before adopting another default engine.

Storage policy is independent of the OzmaPack transport contract. Retain
bounded local formats for boot and recovery. Pilot the existing OzmaOS
SQLite provider behind its interface. Require identity, revision, receipt,
query and denial parity, rollback, crash and power-loss testing, schema
upgrades, disk exhaustion and cancellation before migration. Measure
contention, traversal depth, tail latency, write amplification and footprint.
