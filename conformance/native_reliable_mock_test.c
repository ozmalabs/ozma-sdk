#define _POSIX_C_SOURCE 200809L
#include "../include/ozma/native_reliable.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>

struct mock {
  struct sockaddr_ozma peer;
  uint64_t ms;
  unsigned read_ms;
  unsigned sends, delivered, ack_dropped, duplicate_queued;
  uint8_t q[8][OZMA_MAX_PAYLOAD];
  size_t qn[8];
  unsigned head, tail;
  int drop_first_data, duplicate_data;
};
static int clock_mock(void *c, struct timespec *t) {
  struct mock *m = c;
  t->tv_sec = (time_t)(m->ms / 1000);
  t->tv_nsec = (long)(m->ms % 1000) * 1000000L;
  return 0;
}
static int push(struct mock *m, const void *b, size_t n) {
  assert(m->tail - m->head < 8);
  memcpy(m->q[m->tail % 8], b, n);
  m->qn[m->tail % 8] = n;
  m->tail++;
  return 0;
}
static ssize_t send_mock(void *c, const struct sockaddr_ozma *p, const void *b,
                         size_t n) {
  struct mock *m = c;
  assert(!memcmp(p, &m->peer, sizeof *p));
  m->sends++;
  const uint8_t *x = b;
  if (x[3] == 1) {
    if (m->drop_first_data) {
      m->drop_first_data = 0;
      return (ssize_t)n;
    }
    m->delivered++;
    uint8_t ack[9] = {'O', 'R', 1, 2, x[4], x[5], x[6], x[7], 0};
    if (m->delivered == 1)
      return (ssize_t)n;
    push(m, ack, sizeof ack);
    if (m->duplicate_data && m->delivered == 2) {
      push(m, b, n);
      m->duplicate_queued = 1;
    }
    return (ssize_t)n;
  }
  if (x[3] == 2) {
    if (m->ack_dropped) {
      m->ack_dropped = 0;
      return (ssize_t)n;
    }
    return (ssize_t)n;
  }
  return -1;
}
static ssize_t recv_mock(void *c, struct sockaddr_ozma *p, void *b,
                         size_t cap) {
  struct mock *m = c;
  if (m->head == m->tail) {
    m->ms += 1;
    errno = EAGAIN;
    return -1;
  }
  size_t n = m->qn[m->head % 8];
  m->ms += m->read_ms;
  assert(n <= cap);
  memcpy(b, m->q[m->head % 8], n);
  m->head++;
  *p = m->peer;
  return (ssize_t)n;
}
static struct sockaddr_ozma peer(void) {
  struct sockaddr_ozma p = {.family = AF_OZMA, .service = 0x3412};
  p.node[0] = 7;
  return p;
}
int main(void) {
  struct mock m = {.peer = peer(), .drop_first_data = 1};
  struct ozma_reliable r;
  assert(!ozma_reliable_init_io(&r, 0, &m.peer, 5, 10, send_mock, recv_mock,
                                clock_mock, &m));
  assert(!ozma_reliable_send(&r, "one", 3, 50));
  assert(m.sends == 3); /* first data dropped; retry; ACK path */
  struct mock n = {.peer = peer()};
  struct ozma_reliable rx;
  assert(!ozma_reliable_init_io(&rx, 0, &n.peer, 5, 10, send_mock, recv_mock,
                                clock_mock, &n));
  uint8_t data[13] = {'O', 'R', 1, 1, 0, 0, 0, 1, 0, 3, 'a', 'b', 'c'};
  push(&n, data, sizeof data);
  char out[8] = {0};
  assert(ozma_reliable_receive(&rx, out, sizeof out, 50) == 3 &&
         !memcmp(out, "abc", 3));
  push(&n, data, sizeof data);
  assert(!ozma_reliable_linger(&rx, 10));
  assert(n.sends == 2 && rx.rx_sequence == 1);
  data[12] = 'z';
  push(&n, data, sizeof data);
  assert(ozma_reliable_receive(&rx, out, sizeof out, 50) == -1 &&
         errno == EPROTO);
  assert(n.sends == 2);
  m.drop_first_data = 1;
  assert(ozma_reliable_send(&r, "two", 3, 2) == -1 && errno == ETIMEDOUT);
  assert(!r.initialized);
  assert(!strcmp(out, "abc"));
  struct mock fragments = {.peer = peer(), .drop_first_data = 1};
  assert(!ozma_reliable_init_io(&r, 0, &fragments.peer, 5, 10, send_mock,
                                recv_mock, clock_mock, &fragments));
  static uint8_t large[OZMA_TRANSFER_MAX];
  assert(ozma_transfer_send(&r, large, sizeof large + 1, 100) < 0 &&
         errno == EMSGSIZE);
  assert(!ozma_transfer_send(&r, large, sizeof large, 100));
  assert(r.tx_sequence == 137 && fragments.sends == 139);
  assert(!ozma_transfer_send(&r, NULL, 0, 100));
  fragments.read_ms = 3;
  assert(ozma_transfer_send(&r, large, 481, 5) == -1 && errno == ETIMEDOUT);
  assert(!r.initialized);
  uint8_t part[502] = {'O', 'R', 1,   1, 0, 0, 0, 1, 1,
                       236, 'O', 'T', 1, 0, 0, 0, 1, 225};
  uint8_t final[23] = {'O', 'R', 1, 1, 0, 0,   0, 2, 0, 13,  'O', 'T',
                       1,   1,   0, 0, 1, 225, 0, 0, 1, 224, 42};
  for (unsigned bad = 0; bad < 6; ++bad) {
    struct mock f = {.peer = peer()};
    assert(!ozma_reliable_init_io(&rx, 0, &f.peer, 5, 10, send_mock, recv_mock,
                                  clock_mock, &f));
    push(&f, part, sizeof part);
    push(&f, part, sizeof part);
    push(&f, final, sizeof final);
    if (bad == 1)
      f.q[2][21]--; /* overlap */
    if (bad == 2)
      f.q[2][17]++; /* changed total */
    if (bad == 3)
      f.q[2][13] = 0; /* missing FIN */
    if (bad == 4)
      f.q[2][21]++; /* gap */
    ssize_t got =
        ozma_transfer_receive(&rx, large, bad == 5 ? 480 : sizeof large, 50);
    if (!bad)
      assert(got == 481 && large[480] == 42 && f.sends == 3);
    else
      assert(got == -1 && !rx.initialized &&
             errno == (bad == 5 ? EMSGSIZE : EPROTO) &&
             f.sends == (bad == 5 ? 0u : 2u));
  }
  struct mock slow = {.peer = peer(), .read_ms = 3};
  assert(!ozma_reliable_init_io(&rx, 0, &slow.peer, 5, 10, send_mock,
                                recv_mock, clock_mock, &slow));
  push(&slow, part, sizeof part);
  push(&slow, final, sizeof final);
  assert(ozma_transfer_receive(&rx, large, sizeof large, 5) == -1 &&
         errno == ETIMEDOUT && !rx.initialized && slow.sends == 1);
  puts("native reliable records and ordered transfers: ok");
  return 0;
}
