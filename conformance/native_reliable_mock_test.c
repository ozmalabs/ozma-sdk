#define _POSIX_C_SOURCE 200809L
#include "../include/ozma/native_reliable.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>

struct mock {
  struct sockaddr_ozma peer;
  uint64_t ms;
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
  puts("native reliable mocked loss/drop/duplicate: ok");
  return 0;
}
