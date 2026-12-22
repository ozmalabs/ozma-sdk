#ifndef OZMA_NATIVE_CARRIER_H
#define OZMA_NATIVE_CARRIER_H

/* Bounded framing for opaque sealed Ethernet fixture payloads.  This is not
 * an IP stack and deliberately does not inspect or modify fixture bytes. */
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <unistd.h>

#define OZMA_CARRIER_MIN_PAYLOAD 96u
#define OZMA_CARRIER_MAX_PAYLOAD 1120u
#define OZMA_CARRIER_STREAM_HEADER 2u

enum ozma_carrier_kind {
  OZMA_CARRIER_ETHERNET_DATAGRAM = 1,
  OZMA_CARRIER_CAN_FD = 2,
  OZMA_CARRIER_SERIAL = 3,
  OZMA_CARRIER_USB = 4,
  OZMA_CARRIER_THUNDERBOLT = 5
};

static inline int ozma_carrier_payload_valid(size_t n) {
  return n >= OZMA_CARRIER_MIN_PAYLOAD && n <= OZMA_CARRIER_MAX_PAYLOAD;
}

/* Admission only: CAN-FD cannot contain this fixture range in one frame.
 * It is denied unless a separately supplied ordered adapter will segment it. */
static inline int ozma_carrier_datagram_admit(enum ozma_carrier_kind kind,
                                              size_t n, int ordered_adapter) {
  if (!ozma_carrier_payload_valid(n)) {
    errno = EMSGSIZE;
    return -1;
  }
  if (kind == OZMA_CARRIER_ETHERNET_DATAGRAM)
    return 0;
  if (kind == OZMA_CARRIER_CAN_FD && ordered_adapter)
    return 0;
  errno = (kind == OZMA_CARRIER_CAN_FD) ? EPROTONOSUPPORT : EINVAL;
  return -1;
}

static inline int ozma_carrier__write_all(int fd, const uint8_t *p, size_t n) {
  while (n) {
    ssize_t k = write(fd, p, n);
    if (k < 0) {
      if (errno == EINTR)
        continue;
      return -1;
    }
    if (!k) {
      errno = EIO;
      return -1;
    }
    p += (size_t)k;
    n -= (size_t)k;
  }
  return 0;
}

static inline int ozma_carrier__read_all(int fd, uint8_t *p, size_t n) {
  while (n) {
    ssize_t k = read(fd, p, n);
    if (k < 0) {
      if (errno == EINTR)
        continue;
      return -1;
    }
    if (!k) {
      errno = EPIPE;
      return -1;
    }
    p += (size_t)k;
    n -= (size_t)k;
  }
  return 0;
}

/* Stream framing is a two-byte unsigned big-endian length followed by exactly
 * that many opaque bytes. One call transfers one complete frame. */
static inline int ozma_carrier_stream_send(int fd, const void *payload,
                                           size_t n) {
  if (!payload || !ozma_carrier_payload_valid(n)) {
    errno = EINVAL;
    return -1;
  }
  uint8_t h[2] = {(uint8_t)(n >> 8), (uint8_t)n};
  if (ozma_carrier__write_all(fd, h, sizeof h) < 0)
    return -1;
  return ozma_carrier__write_all(fd, (const uint8_t *)payload, n);
}

/* Returns payload length, or -1. Rejects invalid lengths and undersized output
 * capacity without consuming payload bytes after the header. */
static inline ssize_t ozma_carrier_stream_recv(int fd, void *out, size_t cap) {
  uint8_t h[2];
  if (!out) {
    errno = EINVAL;
    return -1;
  }
  if (ozma_carrier__read_all(fd, h, sizeof h) < 0)
    return -1;
  size_t n = ((size_t)h[0] << 8) | h[1];
  if (!ozma_carrier_payload_valid(n)) {
    errno = EMSGSIZE;
    return -1;
  }
  if (cap < n) {
    errno = EMSGSIZE;
    return -1;
  }
  if (ozma_carrier__read_all(fd, out, n) < 0)
    return -1;
  return (ssize_t)n;
}

#endif
