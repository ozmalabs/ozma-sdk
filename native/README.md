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

For a bounded ordered transfer, use `ozma_transfer_send` and
`ozma_transfer_receive` on both ends of the same exclusive reliable session.
One monotonic deadline covers the entire transfer (0–65536 bytes). Each
record starts with `OT`, version 1, a FIN byte, then big-endian 32-bit total
length and offset. Nonfinal fragments carry 480 bytes. FIN is mandatory on
the last fragment, including the one empty fragment for an empty transfer.
These records fit the compact 512-byte profile including both headers.
The receiver validates size, offset, total and FIN before acknowledging.
Discard partial output and the session after an in-flight error. This is
SDK fragmentation over authenticated datagrams; it does not open a Linux
stream socket or provide concurrent multiplexing.

`native_carrier.h` frames opaque sealed payloads of 96–1120 bytes on a
dedicated ordered stream. Close the stream on malformed lengths, truncated
input or an undersized receive buffer. The caller supplies I/O deadlines.

`native_device.h` uses preopened nonblocking byte streams. Pass an absolute
`CLOCK_MONOTONIC` deadline in milliseconds and an optional cancellation FD
(-1 disables cancellation). Use a separate adapter for each unidirectional
endpoint. Close the stream on any transfer failure: a prefix or part of the
record may already have been consumed. The caller owns all FDs, configures
the device and handles SIGPIPE. Serial PTYs and socketpairs exercise framing;
the FunctionFS and Thunderbolt labels require a compatible device provider.

`native_canfd.h` fragments each record into at most 23 frames with a 14-byte
header and up to 50 data bytes. Maintain one ordered receiver per direction
and peer. Start at sequence 1; retire before wrap. Stop on gaps, duplicates,
invalid offsets or nonzero padding. The Linux helpers expect a caller-bound
CAN_RAW socket with CAN_RAW_FD_FRAMES enabled and use laboratory ID 0x575.
Only use that ID on a private test bus. Reassembly does not authenticate data;
verify the sealed record before delivery.

```sh
cc -std=c11 -Wall -Wextra -Werror -Iinclude native/reliable.c conformance/native_reliable_mock_test.c -o /tmp/native-record-test
cc -std=c11 -Wall -Wextra -Werror -Iinclude conformance/native_carrier.c -lutil -o /tmp/native-carrier-test
cc -std=c11 -Wall -Wextra -Werror -Iinclude native/device.c conformance/native_device.c -pthread -lutil -o /tmp/native-device-test
cc -std=c11 -Wall -Wextra -Werror -Iinclude native/canfd.c conformance/native_canfd.c -o /tmp/native-canfd-test
```

The development kernel pack captures the enrollment executable, mapping
loader, SDK headers, record implementation and in-tree capability probe as
one optional set. A transport-complete QUIC module additionally requires
its matching TLS helper and UAPI. Authenticate the generation head out of
band before staging. Only use trusted build artifacts; signature trailers
are format checks, and the guest kernel enforces module signatures.

The optional `ops_loader`, `ops_standard` and `ops_compact` artifacts must
travel together with the complete native set. They support the OzmaOS
development kernel's BTF message admission profile. Full frame codec ABI
qualification requires additional operations beyond this profile.
