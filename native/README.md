# Native Linux networking development bindings

`include/ozma/native_socket.h` is the experimental family-46 datagram API.
`include/ozma/native_reliable.h` and `native/reliable.c` add half-duplex,
stop-and-wait records. Compile with `-Iinclude` and link `native/reliable.c`.
Use one session on a dedicated socket, one peer and one active reader. The
session stores a pointer to itself; keep it at its initialization address.
Both endpoints must already have a fresh authenticated attachment. Never
restart numbering on a reused attachment.

Each data record has `OR`, version 1, kind 1, a big-endian 32-bit sequence
starting at one, a big-endian 16-bit length and at most 1014 bytes. ACKs use
kind 2, the same sequence and one reserved zero byte. Timeout is a total
monotonic budget. A failed send can mean the ACK was lost after delivery;
discard that session and reconcile the application effect. An ACK confirms
receipt in memory only. After the last receive, call `ozma_reliable_linger`
to answer retransmissions without redelivery. Concurrent bidirectional sends
and crash recovery require a higher-level protocol.

`native_carrier.h` frames opaque sealed payloads of 96–1120 bytes on a
dedicated ordered stream. Close the stream on malformed lengths, truncated
input or an undersized receive buffer. The caller supplies I/O deadlines.
CAN-FD requires a separate ordered adaptation layer. The carrier identifiers
do not imply a driver or hardware qualification.

```sh
cc -std=c11 -Wall -Wextra -Werror -Iinclude native/reliable.c conformance/native_reliable_mock_test.c -o /tmp/native-record-test
cc -std=c11 -Wall -Wextra -Werror -Iinclude conformance/native_carrier.c -lutil -o /tmp/native-carrier-test
```

The development kernel pack captures the enrollment executable, mapping
loader, SDK headers, record implementation and in-tree capability probe as
one optional set. A transport-complete QUIC module additionally requires
its matching TLS helper and UAPI. Authenticate the generation head out of
band before staging. Only use trusted build artifacts; signature trailers
are format checks, and the guest kernel enforces module signatures.
