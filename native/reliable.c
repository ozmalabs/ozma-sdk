/* SPDX-License-Identifier: MIT
 * One dedicated socket per attachment. Discard the session on failed send. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <limits.h>
#include <ozma/native_reliable.h>
#include <poll.h>
#include <time.h>

#define WIRE_HEADER 10u
#define ACK_SIZE 9u
#define WIRE_DATA 1u
#define WIRE_ACK 2u

static ssize_t real_send(void *c, const struct sockaddr_ozma *p, const void *b,
                         size_t n) {
  return ozma_send(((struct ozma_reliable *)c)->fd, p, b, n);
}
static ssize_t real_recv(void *c, struct sockaddr_ozma *p, void *b, size_t n) {
  struct ozma_reliable *r = c;
  struct pollfd f = {.fd = r->fd, .events = POLLIN};
  int k = poll(&f, 1, (int)r->wait_ms);
  if (k == 0) {
    errno = EAGAIN;
    return -1;
  }
  if (k < 0)
    return -1;
  return ozma_recv(r->fd, p, b, n);
}
static int real_now(void *c, struct timespec *t) {
  (void)c;
  return clock_gettime(CLOCK_MONOTONIC, t);
}
static int same_peer(const struct sockaddr_ozma *a,
                     const struct sockaddr_ozma *b) {
  return a->family == b->family && a->service == b->service &&
         memcmp(a->node, b->node, 32) == 0;
}
static int now(struct ozma_reliable *r, struct timespec *t) {
  return r->now_fn(r->io_context, t);
}
static int add_ms(struct timespec *t, uint32_t ms) {
  t->tv_sec += ms / 1000;
  t->tv_nsec += (long)(ms % 1000) * 1000000L;
  if (t->tv_nsec >= 1000000000L) {
    ++t->tv_sec;
    t->tv_nsec -= 1000000000L;
  }
  return 0;
}
static int cmp(const struct timespec *a, const struct timespec *b) {
  return a->tv_sec != b->tv_sec
             ? (a->tv_sec < b->tv_sec ? -1 : 1)
             : (a->tv_nsec == b->tv_nsec ? 0
                                         : (a->tv_nsec < b->tv_nsec ? -1 : 1));
}
static int put(struct ozma_reliable *r, const struct sockaddr_ozma *p,
               const uint8_t *b, size_t n) {
  ssize_t k = r->send_fn(r->io_context, p, b, n);
  if (k < 0)
    return -1;
  if ((size_t)k != n) {
    errno = EIO;
    return -1;
  }
  return 0;
}
static int ack(struct ozma_reliable *r, uint32_t seq) {
  uint8_t b[ACK_SIZE] = {'O', 'R', 1, WIRE_ACK, 0, 0, 0, 0, 0};
  b[4] = (uint8_t)(seq >> 24);
  b[5] = (uint8_t)(seq >> 16);
  b[6] = (uint8_t)(seq >> 8);
  b[7] = (uint8_t)seq;
  return put(r, &r->peer, b, sizeof b);
}
static uint32_t getseq(const uint8_t *b) {
  return ((uint32_t)b[4] << 24) | ((uint32_t)b[5] << 16) |
         ((uint32_t)b[6] << 8) | b[7];
}
static int valid(const struct sockaddr_ozma *p) {
  if (!p || p->family != AF_OZMA || !p->service) {
    errno = EINVAL;
    return 0;
  }
  uint8_t x = 0;
  for (size_t i = 0; i < 32; i++)
    x |= p->node[i];
  if (!x) {
    errno = EINVAL;
    return 0;
  }
  return 1;
}
static void arm_wait(struct ozma_reliable *r, const struct timespec *due,
                     const struct timespec *end) {
  struct timespec t;
  uint64_t ms;
  if (now(r, &t) < 0) {
    r->wait_ms = 0;
    return;
  }
  const struct timespec *x = cmp(due, end) < 0 ? due : end;
  if (cmp(&t, x) >= 0) {
    r->wait_ms = 0;
    return;
  }
  int64_t ns =
      (int64_t)(x->tv_sec - t.tv_sec) * 1000000000LL + x->tv_nsec - t.tv_nsec;
  ms = (ns + 999999) / 1000000;
  r->wait_ms = ms > INT_MAX ? INT_MAX : (uint32_t)ms;
}
int ozma_reliable_init_io(struct ozma_reliable *r, int fd,
                          const struct sockaddr_ozma *p, uint32_t retry,
                          uint32_t linger, ozma_reliable_send_fn s,
                          ozma_reliable_recv_fn v, ozma_reliable_now_fn n,
                          void *c) {
  if (!r || !valid(p) || !retry || !s || !v || !n) {
    if (errno == 0)
      errno = EINVAL;
    return -1;
  }
  memset(r, 0, sizeof *r);
  r->fd = fd;
  r->peer = *p;
  r->have_peer = 1;
  r->retry_ms = retry;
  r->linger_ms = linger;
  r->send_fn = s;
  r->recv_fn = v;
  r->now_fn = n;
  r->io_context = c;
  r->initialized = 1;
  return 0;
}
int ozma_reliable_init(struct ozma_reliable *r, int fd,
                       const struct sockaddr_ozma *p, uint32_t retry,
                       uint32_t linger) {
  if (!r) {
    errno = EINVAL;
    return -1;
  }
  if (ozma_reliable_init_io(r, fd, p, retry, linger, real_send, real_recv,
                            real_now, r) < 0)
    return -1;
  r->fd = fd;
  return 0;
}
static int send_until(struct ozma_reliable *r, const void *data, size_t len,
                      struct timespec end) {
  struct timespec cur, next;
  if (r->tx_sequence == UINT32_MAX) {
    errno = EOVERFLOW;
    return -1;
  }
  uint32_t seq = ++r->tx_sequence;
  r->initialized = 0; /* An uncertain delivery must not advance this session. */
  uint8_t b[OZMA_MAX_PAYLOAD] = {'O', 'R', 1, WIRE_DATA, 0, 0, 0, 0, 0};
  b[4] = seq >> 24;
  b[5] = seq >> 16;
  b[6] = seq >> 8;
  b[7] = seq;
  b[8] = (uint8_t)(len >> 8);
  b[9] = (uint8_t)len;
  if (len)
    memcpy(b + WIRE_HEADER, data, len);
  size_t size = WIRE_HEADER + len;
  for (;;) {
    if (now(r, &cur) < 0)
      return -1;
    if (cmp(&cur, &end) >= 0) {
      errno = ETIMEDOUT;
      return -1;
    }
    if (put(r, &r->peer, b, size) < 0)
      return -1;
    if (now(r, &cur) < 0)
      return -1;
    add_ms(&cur, r->retry_ms);
    if (cmp(&cur, &end) > 0)
      cur = end;
    for (;;) {
      if (now(r, &next) < 0)
        return -1;
      if (cmp(&next, &cur) >= 0)
        break;
      arm_wait(r, &cur, &end);
      struct sockaddr_ozma from;
      uint8_t in[OZMA_MAX_PAYLOAD];
      ssize_t got = r->recv_fn(r->io_context, &from, in, sizeof in);
      if (got < 0) {
        if (errno == EINTR)
          continue;
        if (errno == EAGAIN || errno == EWOULDBLOCK)
          continue;
        return -1;
      }
      if (!same_peer(&from, &r->peer) || got != (ssize_t)ACK_SIZE ||
          memcmp(in, "OR\1", 3) || in[3] != WIRE_ACK)
        continue;
      if (getseq(in) == seq && in[8] == 0) {
        if (now(r, &next) < 0)
          return -1;
        if (cmp(&next, &end) >= 0) {
          errno = ETIMEDOUT;
          return -1;
        }
        r->initialized = 1;
        return 0;
      }
    }
    if (now(r, &next) < 0)
      return -1;
    if (cmp(&next, &end) >= 0) {
      errno = ETIMEDOUT;
      return -1;
    }
  }
}
int ozma_reliable_send(struct ozma_reliable *r, const void *data, size_t len,
                       uint32_t timeout) {
  if (!r || !r->initialized || (!data && len) ||
      len > OZMA_RELIABLE_MAX_RECORD || !timeout) {
    errno = EINVAL;
    return -1;
  }
  struct timespec end;
  if (now(r, &end) < 0)
    return -1;
  add_ms(&end, timeout);
  return send_until(r, data, len, end);
}

/* OT v1: magic, version, FIN, total length and byte offset (big endian).
 * The reliable record sequence identifies fragments across transfers. */
#define FRAGMENT_HEADER 12u
struct transfer {
  size_t offset, total;
};
static void store32(uint8_t *p, uint32_t v) {
  for (int i = 3; i >= 0; --i) {
    p[i] = (uint8_t)v;
    v >>= 8;
  }
}
static ssize_t receive_until(struct ozma_reliable *r, void *out, size_t cap,
                             struct timespec end, struct transfer *transfer) {
  struct timespec n;
  for (;;) {
    if (now(r, &n) < 0)
      return -1;
    if (cmp(&n, &end) >= 0) {
      errno = ETIMEDOUT;
      return -1;
    }
    arm_wait(r, &end, &end);
    struct sockaddr_ozma from;
    uint8_t b[OZMA_MAX_PAYLOAD];
    ssize_t k = r->recv_fn(r->io_context, &from, b, sizeof b);
    if (k < 0) {
      if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)
        continue;
      return -1;
    }
    if (!same_peer(&from, &r->peer) || k < (ssize_t)WIRE_HEADER ||
        memcmp(b, "OR\1", 3) || b[3] != WIRE_DATA)
      continue;
    size_t len = ((size_t)b[8] << 8) | b[9];
    if ((size_t)k != WIRE_HEADER + len || len > OZMA_RELIABLE_MAX_RECORD) {
      errno = EPROTO;
      return -1;
    }
    uint32_t seq = getseq(b);
    if (r->rx_valid && seq == r->rx_sequence) {
      if (len != r->last_length ||
          memcmp(b + WIRE_HEADER, r->last_record, len)) {
        errno = EPROTO;
        return -1;
      }
      if (ack(r, seq) < 0)
        return -1;
      continue;
    }
    if (!seq || seq != r->rx_sequence + 1u) {
      errno = EPROTO;
      return -1;
    }
    if (now(r, &n) < 0)
      return -1;
    if (cmp(&n, &end) >= 0) {
      errno = ETIMEDOUT;
      return -1;
    }
    const uint8_t *record = b + WIRE_HEADER;
    size_t copied = len;
    if (transfer) {
      if (len < FRAGMENT_HEADER || memcmp(record, "OT\1", 3)) {
        errno = EPROTO;
        return -1;
      }
      size_t total = getseq(record), offset = getseq(record + 4);
      copied -= FRAGMENT_HEADER;
      if (total > OZMA_TRANSFER_MAX || offset != transfer->offset ||
          (offset && total != transfer->total) || offset > total ||
          copied > total - offset || copied > OZMA_TRANSFER_CHUNK ||
          record[3] != (copied == total - offset) ||
          (!record[3] && copied != OZMA_TRANSFER_CHUNK)) {
        errno = EPROTO;
        return -1;
      }
      if (total > cap) {
        errno = EMSGSIZE;
        return -1;
      }
      transfer->total = total;
      if (copied)
        memcpy((uint8_t *)out + offset, record + FRAGMENT_HEADER, copied);
      transfer->offset += copied;
    } else if (len > cap) {
      errno = EMSGSIZE;
      return -1;
    } else if (len)
      memcpy(out, record, len);
    r->rx_sequence = seq;
    r->rx_valid = 1;
    r->last_length = len;
    if (len)
      memcpy(r->last_record, record, len);
    if (ack(r, seq) < 0)
      return -1;
    return (ssize_t)copied;
  }
}
ssize_t ozma_reliable_receive(struct ozma_reliable *r, void *out, size_t cap,
                              uint32_t timeout) {
  if (!r || !r->initialized || (!out && cap) || !timeout) {
    errno = EINVAL;
    return -1;
  }
  struct timespec end;
  if (now(r, &end) < 0)
    return -1;
  add_ms(&end, timeout);
  return receive_until(r, out, cap, end, NULL);
}

int ozma_transfer_send(struct ozma_reliable *r, const void *data, size_t len,
                       uint32_t timeout) {
  if (!r || !r->initialized || (!data && len) || !timeout) {
    errno = EINVAL;
    return -1;
  }
  if (len > OZMA_TRANSFER_MAX) {
    errno = EMSGSIZE;
    return -1;
  }
  struct timespec end;
  if (now(r, &end) < 0)
    return -1;
  add_ms(&end, timeout);
  size_t offset = 0;
  do {
    uint8_t fragment[FRAGMENT_HEADER + OZMA_TRANSFER_CHUNK] = {'O', 'T', 1};
    size_t chunk = len - offset;
    if (chunk > OZMA_TRANSFER_CHUNK)
      chunk = OZMA_TRANSFER_CHUNK;
    fragment[3] = offset + chunk == len;
    store32(fragment + 4, len);
    store32(fragment + 8, offset);
    if (chunk)
      memcpy(fragment + FRAGMENT_HEADER, (const uint8_t *)data + offset, chunk);
    if (send_until(r, fragment, FRAGMENT_HEADER + chunk, end) < 0) {
      r->initialized = 0;
      return -1;
    }
    offset += chunk;
  } while (offset < len);
  return 0;
}
ssize_t ozma_transfer_receive(struct ozma_reliable *r, void *out, size_t cap,
                              uint32_t timeout) {
  if (!r || !r->initialized || (!out && cap) || !timeout) {
    errno = EINVAL;
    return -1;
  }
  struct timespec end;
  if (now(r, &end) < 0)
    return -1;
  add_ms(&end, timeout);
  struct transfer transfer = {0};
  do {
    if (receive_until(r, out, cap, end, &transfer) < 0) {
      r->initialized = 0;
      return -1;
    }
  } while (transfer.offset < transfer.total);
  return (ssize_t)transfer.total;
}
int ozma_reliable_linger(struct ozma_reliable *r, uint32_t timeout) {
  if (!r || !r->initialized || !r->rx_valid) {
    errno = EINVAL;
    return -1;
  }
  uint32_t total = timeout < r->linger_ms ? timeout : r->linger_ms;
  struct timespec end, n;
  if (now(r, &end) < 0)
    return -1;
  add_ms(&end, total);
  for (;;) {
    if (now(r, &n) < 0)
      return -1;
    if (cmp(&n, &end) >= 0)
      break;
    arm_wait(r, &end, &end);
    struct sockaddr_ozma from;
    uint8_t b[OZMA_MAX_PAYLOAD];
    ssize_t k = r->recv_fn(r->io_context, &from, b, sizeof b);
    if (k < 0) {
      if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)
        continue;
      return -1;
    }
    if (same_peer(&from, &r->peer) &&
        k == (ssize_t)(WIRE_HEADER + r->last_length) &&
        (((size_t)b[8] << 8) | b[9]) == r->last_length &&
        !memcmp(b + WIRE_HEADER, r->last_record, r->last_length) &&
        !memcmp(b, "OR\1", 3) && b[3] == WIRE_DATA &&
        getseq(b) == r->rx_sequence)
      if (ack(r, r->rx_sequence) < 0)
        return -1;
  }
  return 0;
}
