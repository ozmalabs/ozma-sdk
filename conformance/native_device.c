#define _POSIX_C_SOURCE 200809L
#include "ozma/native_device.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <pty.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/types.h>
#include <termios.h>
#include <time.h>

static int64_t deadline(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000 + 1500;
}
struct job {
  struct ozma_native_device *d;
  uint8_t data[128];
};
static void *sender(void *v) {
  struct job *j = v;
  assert(ozma_native_device_send(j->d, j->data, sizeof j->data, deadline()) ==
         0);
  return 0;
}
int main(void) {
  int s[2];
  assert(socketpair(AF_UNIX, SOCK_STREAM, 0, s) == 0);
  for (int i = 0; i < 2; i++)
    assert(fcntl(s[i], F_SETFL, fcntl(s[i], F_GETFL) | O_NONBLOCK) == 0);
  struct ozma_native_device a, b;
  assert(ozma_native_device_init(&a, s[0], -1,
                                 OZMA_NATIVE_DEVICE_USB_FUNCTIONFS_BULK) == 0);
  assert(ozma_native_device_init(&b, s[1], -1,
                                 OZMA_NATIVE_DEVICE_THUNDERBOLT) == 0);
  struct job j = {.d = &a};
  memset(j.data, 0x5a, sizeof j.data);
  pthread_t th;
  assert(pthread_create(&th, 0, sender, &j) == 0);
  uint8_t out[128];
  memset(out, 0, sizeof out);
  assert(ozma_native_device_recv(&b, out, sizeof out, deadline()) ==
         (ssize_t)sizeof out);
  assert(memcmp(out, j.data, sizeof out) == 0);
  pthread_join(th, 0);
  int cancel[2];
  assert(pipe(cancel) == 0);
  assert(ozma_native_device_init(&a, s[0], cancel[0],
                                 OZMA_NATIVE_DEVICE_USB_FUNCTIONFS_BULK) == 0);
  assert(write(cancel[1], "x", 1) == 1);
  assert(ozma_native_device_send(&a, j.data, sizeof j.data, deadline()) < 0 &&
         errno == ECANCELED);
  close(cancel[0]);
  close(cancel[1]);
  assert(ozma_native_device_init(&a, s[0], -1, OZMA_NATIVE_DEVICE_SERIAL) == 0);
  assert(ozma_native_device_send(&a, j.data, sizeof j.data, 0) < 0 &&
         errno == ETIMEDOUT);
  assert(write(s[0], "\0\x60x", 3) == 3);
  memset(out, 0xa5, sizeof out);
  assert(ozma_native_device_recv(&b, out, sizeof out, deadline() - 1400) < 0 &&
         errno == ETIMEDOUT);
  for (size_t i = 0; i < sizeof out; i++)
    assert(out[i] == 0xa5);
  /* Backpressure: no peer reader means bounded send timeout. */
  int tiny = 1024;
  assert(setsockopt(s[0], SOL_SOCKET, SO_SNDBUF, &tiny, sizeof tiny) == 0);
  uint8_t fill[4096];
  memset(fill, 1, sizeof fill);
  for (;;) {
    ssize_t n = write(s[0], fill, sizeof fill);
    if (n < 0) {
      assert(errno == EAGAIN || errno == EWOULDBLOCK);
      break;
    }
    assert(n > 0);
  }
  uint8_t big[OZMA_CARRIER_MAX_PAYLOAD];
  memset(big, 1, sizeof big);
  int64_t soon = deadline() - 1400;
  assert(ozma_native_device_send(&a, big, sizeof big, soon) < 0);
  assert(errno == ETIMEDOUT);
  assert(errno == ETIMEDOUT);
  close(s[0]);
  close(s[1]);
  int master, slave;
  assert(openpty(&master, &slave, 0, 0, 0) == 0);
  struct termios tio;
  assert(tcgetattr(slave, &tio) == 0);
  tio.c_iflag = 0;
  tio.c_oflag = 0;
  tio.c_lflag = 0;
  tio.c_cflag |= CS8;
  assert(tcsetattr(slave, TCSANOW, &tio) == 0);
  assert(fcntl(master, F_SETFL, fcntl(master, F_GETFL) | O_NONBLOCK) == 0);
  assert(ozma_native_device_init(&a, master, -1, OZMA_NATIVE_DEVICE_SERIAL) ==
         0);
  assert(ozma_native_device_send(&a, j.data, sizeof j.data, deadline()) == 0);
  uint8_t wire[130];
  assert(!ozma_carrier__read_all(slave, wire, sizeof wire));
  assert(wire[0] == 0 && wire[1] == 128 && memcmp(wire + 2, j.data, 128) == 0);
  close(master);
  close(slave);
  return 0;
}
