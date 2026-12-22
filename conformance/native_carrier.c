#define _GNU_SOURCE
#include "ozma/native_carrier.h"
#include <assert.h>
#include <fcntl.h>
#include <pty.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <termios.h>

int main(void) {
  int sv[2];
  assert(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0);
  /* Bidirectional socketpair avoids a blocking full-buffer write. */
  uint8_t in[96] = {0}, out[1120];
  assert(ozma_carrier_stream_send(sv[0], in, sizeof in) == 0);
  assert(ozma_carrier_stream_recv(sv[1], out, sizeof out) == 96);
  close(sv[0]);
  close(sv[1]);

  int master, slave;
  assert(openpty(&master, &slave, NULL, NULL, NULL) == 0);
  struct termios t;
  assert(tcgetattr(slave, &t) == 0);
  cfmakeraw(&t);
  assert(tcsetattr(slave, TCSANOW, &t) == 0);
  /* PTY echo is disabled in raw mode; transfer using the opposite endpoint. */
  uint8_t p[96], q[1120];
  memset(p, 0xa5, sizeof p);
  assert(ozma_carrier_stream_send(master, p, sizeof p) == 0);
  assert(ozma_carrier_stream_recv(slave, q, sizeof q) == 96);
  assert(memcmp(p, q, sizeof p) == 0);
  close(master);
  close(slave);

  assert(ozma_carrier_datagram_admit(OZMA_CARRIER_ETHERNET_DATAGRAM, 96, 0) ==
         0);
  assert(ozma_carrier_datagram_admit(OZMA_CARRIER_ETHERNET_DATAGRAM, 1120, 0) ==
         0);
  errno = 0;
  assert(ozma_carrier_datagram_admit(OZMA_CARRIER_CAN_FD, 96, 0) < 0 &&
         errno == EPROTONOSUPPORT);
  assert(ozma_carrier_datagram_admit(OZMA_CARRIER_CAN_FD, 96, 1) == 0);
  errno = 0;
  assert(ozma_carrier_datagram_admit(OZMA_CARRIER_ETHERNET_DATAGRAM, 95, 0) <
             0 &&
         errno == EMSGSIZE);
  errno = 0;
  assert(ozma_carrier_datagram_admit(OZMA_CARRIER_ETHERNET_DATAGRAM, 1121, 0) <
             0 &&
         errno == EMSGSIZE);

  /* Malformed wire length is rejected; insufficient output is also negative. */
  assert(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0);
  uint8_t bad[2] = {0, 95};
  assert(write(sv[0], bad, sizeof bad) == 2);
  errno = 0;
  assert(ozma_carrier_stream_recv(sv[1], out, sizeof out) < 0 &&
         errno == EMSGSIZE);
  close(sv[0]);
  close(sv[1]);
  puts("native carrier conformance: ok");
  return 0;
}
