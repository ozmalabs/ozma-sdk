#include "ozma/native_canfd.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>

int main(void) {
  uint8_t record[96], out[1120];
  memset(record, 0x5a, sizeof record);
  struct ozma_canfd_rx rx;
  size_t got = 0;
  ozma_canfd_rx_init(&rx, 7);
  uint8_t f[64];
  ssize_t n = ozma_canfd_encode(7, 0, record, sizeof record, f);
  assert(n == 64);
  assert(ozma_canfd_rx_feed(&rx, 7, f, (size_t)n, out, sizeof out, &got) == 0);
  n = ozma_canfd_encode(7, 50, record, sizeof record, f);
  assert(n == 64);
  assert(ozma_canfd_rx_feed(&rx, 7, f, (size_t)n, out, sizeof out, &got) == 1);
  assert(got == sizeof record && !memcmp(record, out, got));
  uint8_t large[OZMA_CARRIER_MAX_PAYLOAD];
  memset(large, 0x3c, sizeof large);
  for (size_t len = 96; len <= sizeof large; len++) {
    ozma_canfd_rx_init(&rx, 1);
    size_t fragments = 0;
    for (size_t offset = 0; offset < len; offset += OZMA_CANFD_MAX_CHUNK) {
      n = ozma_canfd_encode(1, offset, large, len, f);
      assert(n > 0 && n <= 64);
      assert(ozma_canfd_rx_feed(&rx, 1, f, n, out, sizeof out, &got) ==
             (offset + 50 >= len));
      fragments++;
    }
    assert(fragments <= OZMA_CANFD_MAX_FRAMES && got == len &&
           !memcmp(out, large, len));
  }
  ozma_canfd_rx_init(&rx, 2);
  assert(ozma_canfd_encode(2, 0, record, sizeof record, f) == 64);
  assert(ozma_canfd_rx_feed(&rx, 2, f, 64, out, sizeof out, &got) == 0);
  assert(ozma_canfd_encode(2, 50, record, sizeof record, f) == 64);
  f[63] = 1;
  assert(ozma_canfd_rx_feed(&rx, 2, f, 64, out, sizeof out, &got) < 0);

  /* Gap and duplicate reject the damaged record; the following fresh sequence
   * remains usable after resetting the receiver for a new stream. */
  ozma_canfd_rx_init(&rx, 9);
  assert(ozma_canfd_encode(9, 0, record, sizeof record, f) == 64);
  assert(ozma_canfd_rx_feed(&rx, 9, f, 64, out, sizeof out, &got) == 0);
  assert(ozma_canfd_rx_feed(&rx, 9, f, 64, out, sizeof out, &got) < 0);
  ozma_canfd_rx_init(&rx, 10);
  assert(ozma_canfd_encode(11, 0, record, sizeof record, f) == 64);
  assert(ozma_canfd_rx_feed(&rx, 11, f, 64, out, sizeof out, &got) < 0);
  ozma_canfd_rx_init(&rx, 12);
  assert(ozma_canfd_encode(12, 0, record, sizeof record, f) == 64);
  f[0] = 'X';
  errno = 0;
  assert(ozma_canfd_rx_feed(&rx, 12, f, 64, out, sizeof out, &got) < 0 &&
         errno == EPROTO);

#ifdef __linux__
  /* The fd adapter is intentionally generic read/write on an already supplied
   * CAN-FD-shaped descriptor; socketpair exercises framing without hardware. */
  int sv[2];
  assert(socketpair(AF_UNIX, SOCK_DGRAM, 0, sv) == 0);
  assert(ozma_canfd_write_frame(sv[0], 20, 0, record, sizeof record) == 0);
  struct canfd_frame cf;
  assert(ozma_canfd_read_frame(sv[1], &cf) == 64);
  ozma_canfd_rx_init(&rx, 20);
  assert(ozma_canfd_rx_feed(&rx, 20, cf.data, cf.len, out, sizeof out, &got) ==
         0);
  assert(ozma_canfd_write_frame(sv[0], 20, 50, record, sizeof record) == 0);
  assert(ozma_canfd_read_frame(sv[1], &cf) == 64);
  assert(ozma_canfd_rx_feed(&rx, 20, cf.data, cf.len, out, sizeof out, &got) ==
         1);
  assert(got == sizeof record && !memcmp(record, out, got));
  close(sv[0]);
  close(sv[1]);
#endif
  puts("native CAN-FD conformance: ok");
  return 0;
}
