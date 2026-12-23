#ifndef OZMA_NATIVE_RELIABLE_H
#define OZMA_NATIVE_RELIABLE_H

/* Bounded stop-and-wait records for native_socket.h. */
#include "native_socket.h"
#include <time.h>

#define OZMA_RELIABLE_MAX_RECORD (OZMA_MAX_PAYLOAD - 10u)
#define OZMA_RELIABLE_DEFAULT_RETRY_MS 100u
#define OZMA_TRANSFER_MAX 65536u
#define OZMA_TRANSFER_CHUNK 480u

typedef ssize_t (*ozma_reliable_send_fn)(void *, const struct sockaddr_ozma *,
                                         const void *, size_t);
typedef ssize_t (*ozma_reliable_recv_fn)(void *, struct sockaddr_ozma *, void *,
                                         size_t);
typedef int (*ozma_reliable_now_fn)(void *, struct timespec *);

struct ozma_reliable {
  int fd;
  struct sockaddr_ozma peer;
  uint32_t tx_sequence, rx_sequence;
  uint32_t retry_ms;
  uint32_t linger_ms;
  uint32_t wait_ms; /* internal bounded poll wait for the default adapter */
  uint8_t initialized, have_peer, rx_valid;
  uint8_t last_record[OZMA_RELIABLE_MAX_RECORD];
  size_t last_length;
  ozma_reliable_send_fn send_fn;
  ozma_reliable_recv_fn recv_fn;
  ozma_reliable_now_fn now_fn;
  void *io_context;
};

/* Uses ozma_send/ozma_recv and CLOCK_MONOTONIC when callbacks are NULL. */
int ozma_reliable_init(struct ozma_reliable *, int fd,
                       const struct sockaddr_ozma *expected_peer,
                       uint32_t retry_ms, uint32_t linger_ms);
/* Test/host adapter: callbacks retain the same semantics as ozma_send/recv. */
int ozma_reliable_init_io(struct ozma_reliable *, int fd,
                          const struct sockaddr_ozma *expected_peer,
                          uint32_t retry_ms, uint32_t linger_ms,
                          ozma_reliable_send_fn, ozma_reliable_recv_fn,
                          ozma_reliable_now_fn, void *context);
/* timeout_ms is a total monotonic deadline, not a per-retry timeout. The
 * underlying receive callback must return periodically (e.g. nonblocking or
 * with a bounded socket timeout) so the deadline can be observed. */
int ozma_reliable_send(struct ozma_reliable *, const void *, size_t,
                       uint32_t timeout_ms);
/* Returns record length; -1 on error/timeout, errno=ETIMEDOUT on deadline. */
ssize_t ozma_reliable_receive(struct ozma_reliable *, void *, size_t,
                              uint32_t timeout_ms);
/* ACKs any duplicate final record during the configured linger interval. */
int ozma_reliable_linger(struct ozma_reliable *, uint32_t timeout_ms);

/* Half-duplex, ordered transfer on an exclusive reliable session. Both ends
 * must opt in. A single deadline covers all fragments and retries. Discard
 * the session and partial output after an in-flight error. Linger at the
 * receiver after the final transfer to acknowledge a repeated last record. */
int ozma_transfer_send(struct ozma_reliable *, const void *, size_t,
                       uint32_t timeout_ms);
ssize_t ozma_transfer_receive(struct ozma_reliable *, void *, size_t capacity,
                              uint32_t timeout_ms);

#endif
