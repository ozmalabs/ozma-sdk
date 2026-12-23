#include "ozma/native_canfd.h"
#include <errno.h>

static size_t canonical_dlc(size_t n) {
  static const uint8_t lengths[] = {0, 1,  2,  3,  4,  5,  6,  7,
                                    8, 12, 16, 20, 24, 32, 48, 64};
  for (size_t i = 0; i < sizeof lengths; ++i)
    if (lengths[i] >= n)
      return lengths[i];
  return 0;
}
static void put16(uint8_t *p, uint16_t n) {
  p[0] = (uint8_t)(n >> 8);
  p[1] = (uint8_t)n;
}
static uint16_t get16(const uint8_t *p) {
  return (uint16_t)((p[0] << 8) | p[1]);
}
static void put32(uint8_t *p, uint32_t n) {
  p[0] = n >> 24;
  p[1] = n >> 16;
  p[2] = n >> 8;
  p[3] = n;
}
static uint32_t get32(const uint8_t *p) {
  return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
         ((uint32_t)p[2] << 8) | p[3];
}

ssize_t ozma_canfd_encode(uint32_t seq, uint16_t off, const void *record,
                          size_t len, uint8_t wire[OZMA_CANFD_MAX_WIRE]) {
  if (!seq || !record || !wire || !ozma_carrier_payload_valid(len) ||
      off >= len || off % OZMA_CANFD_MAX_CHUNK) {
    errno = EINVAL;
    return -1;
  }
  size_t chunk = len - off;
  if (chunk > OZMA_CANFD_MAX_CHUNK)
    chunk = OZMA_CANFD_MAX_CHUNK;
  size_t actual = OZMA_CANFD_HEADER + chunk, dlc = canonical_dlc(actual);
  wire[0] = 'O';
  wire[1] = 'C';
  wire[2] = 1;
  wire[3] = (off == 0 ? 1 : 0) | ((off + chunk == len) ? 2 : 0);
  put32(wire + 4, seq);
  put16(wire + 8, (uint16_t)len);
  put16(wire + 10, off);
  wire[12] = (uint8_t)(chunk >> 8);
  wire[13] = (uint8_t)chunk;
  memcpy(wire + 14, (const uint8_t *)record + off, chunk);
  memset(wire + actual, 0, dlc - actual);
  return (ssize_t)dlc;
}
void ozma_canfd_rx_init(struct ozma_canfd_rx *rx, uint32_t first) {
  if (rx) {
    memset(rx, 0, sizeof *rx);
    rx->next_sequence = first;
  }
}
int ozma_canfd_rx_feed(struct ozma_canfd_rx *r, uint32_t seq, const void *v,
                       size_t n, void *out, size_t cap, size_t *outlen) {
  if (!r || !v || !out || !outlen || !seq || !n || n > 64) {
    errno = EINVAL;
    return -1;
  }
  const uint8_t *p = v;
  size_t chunk = n >= 14 ? get16(p + 12) : 0;
  if (n < 14 || p[0] != 'O' || p[1] != 'C' || p[2] != 1 || (p[3] & ~3) ||
      get32(p + 4) != seq) {
    errno = EPROTO;
    return -1;
  }
  uint16_t total = get16(p + 8), off = get16(p + 10);
  size_t data = chunk;
  size_t actual = 14 + data, dlc = canonical_dlc(actual);
  if (!ozma_carrier_payload_valid(total) || !data || off + data > total ||
      chunk > OZMA_CANFD_MAX_CHUNK || n != dlc || !!(p[3] & 1) != (off == 0) ||
      !!(p[3] & 2) != (off + data == total)) {
    errno = EPROTO;
    return -1;
  }
  if (off % OZMA_CANFD_MAX_CHUNK ||
      (off + data < total && data != OZMA_CANFD_MAX_CHUNK)) {
    errno = EPROTO;
    return -1;
  }
  for (size_t i = actual; i < n; i++)
    if (p[i]) {
      errno = EPROTO;
      return -1;
    }
  if (!r->active) {
    if (seq != r->next_sequence || off) {
      errno = EPROTO;
      return -1;
    }
    r->active = 1;
    r->total = total;
    r->offset = 0;
  }
  if (seq != r->next_sequence || total != r->total || off != r->offset) {
    r->active = 0;
    errno = EPROTO;
    return -1;
  }
  memcpy(r->record + off, p + 14, data);
  r->offset = (uint16_t)(off + data);
  if (r->offset < r->total)
    return 0;
  if (cap < r->total) {
    r->active = 0;
    errno = EMSGSIZE;
    return -1;
  }
  memcpy(out, r->record, r->total);
  *outlen = r->total;
  r->active = 0;
  r->next_sequence++;
  return 1;
}
#ifdef __linux__
int ozma_canfd_write_frame(int fd, uint32_t seq, uint16_t off, const void *rec,
                           size_t len) {
  struct canfd_frame f = {0};
  ssize_t n = ozma_canfd_encode(seq, off, rec, len, f.data);
  if (n < 0)
    return -1;
  f.can_id = OZMA_CANFD_TEST_ID;
  f.len = (uint8_t)n;
  f.flags = CANFD_FDF;
  ssize_t w;
  do {
    w = write(fd, &f, sizeof f);
  } while (w < 0 && errno == EINTR);
  if (w != (ssize_t)sizeof f) {
    if (w >= 0)
      errno = EIO;
    return -1;
  }
  return 0;
}
ssize_t ozma_canfd_read_frame(int fd, struct canfd_frame *f) {
  if (!f) {
    errno = EINVAL;
    return -1;
  }
  struct canfd_frame tmp;
  ssize_t n;
  do {
    n = read(fd, &tmp, sizeof tmp);
  } while (n < 0 && errno == EINTR);
  if (n < 0)
    return -1;
  if (n != (ssize_t)sizeof tmp || tmp.can_id != OZMA_CANFD_TEST_ID ||
      tmp.len > 64 || tmp.len < 16 || canonical_dlc(tmp.len) != tmp.len ||
      (tmp.flags & ~CANFD_FDF)) {
    errno = EPROTO;
    return -1;
  }
  *f = tmp;
  return tmp.len;
}
#endif
