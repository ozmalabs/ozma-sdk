#define _POSIX_C_SOURCE 200809L
#include "ozma/native_device.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <time.h>
#include <unistd.h>

static int64_t now_ms(void) {
  struct timespec ts;
  if (clock_gettime(CLOCK_MONOTONIC, &ts) < 0)
    return -1;
  return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

int ozma_native_device_init(struct ozma_native_device *d, int fd, int cancel_fd,
                            enum ozma_native_device_transport transport) {
  if (!d || fd < 0 || cancel_fd == fd || (cancel_fd < -1) ||
      (transport != OZMA_NATIVE_DEVICE_USB_FUNCTIONFS_BULK &&
       transport != OZMA_NATIVE_DEVICE_SERIAL &&
       transport != OZMA_NATIVE_DEVICE_THUNDERBOLT)) {
    errno = EINVAL;
    return -1;
  }
  int flags = fcntl(fd, F_GETFL);
  if (flags < 0)
    return -1;
  if (!(flags & O_NONBLOCK)) {
    errno = EINVAL;
    return -1;
  }
  d->fd = fd;
  d->cancel_fd = cancel_fd;
  d->transport = transport;
  return 0;
}

static int wait_io(const struct ozma_native_device *d, short events,
                   int64_t deadline) {
  for (;;) {
    int64_t now = now_ms();
    if (now < 0)
      return -1;
    if (now >= deadline) {
      errno = ETIMEDOUT;
      return -1;
    }
    int64_t left = deadline - now;
    int timeout = left > 2147483647 ? 2147483647 : (int)left;
    struct pollfd p[2] = {{d->fd, events, 0}, {d->cancel_fd, POLLIN, 0}};
    int n = poll(p, d->cancel_fd >= 0 ? 2 : 1, timeout);
    if (n < 0) {
      if (errno == EINTR)
        continue;
      return -1;
    }
    if (!n) {
      errno = ETIMEDOUT;
      return -1;
    }
    if (d->cancel_fd >= 0 && p[1].revents) {
      errno = ECANCELED;
      return -1;
    }
    if (p[0].revents & (events | POLLHUP | POLLERR | POLLNVAL))
      return 0;
  }
}

static int transfer(const struct ozma_native_device *d, uint8_t *p, size_t n,
                    short events, int64_t deadline) {
  while (n) {
    if (wait_io(d, events, deadline) < 0)
      return -1;
    ssize_t k = events == POLLOUT ? write(d->fd, p, n) : read(d->fd, p, n);
    if (k < 0) {
      if (errno == EINTR)
        continue;
      if (errno != EAGAIN && errno != EWOULDBLOCK)
        return -1;
      continue;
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

int ozma_native_device_send(const struct ozma_native_device *d,
                            const void *payload, size_t length,
                            int64_t deadline) {
  if (!d || !payload || !ozma_carrier_payload_valid(length)) {
    errno = EINVAL;
    return -1;
  }
  uint8_t h[2] = {(uint8_t)(length >> 8), (uint8_t)length};
  if (transfer(d, h, sizeof h, POLLOUT, deadline) < 0)
    return -1;
  return transfer(d, (uint8_t *)(uintptr_t)payload, length, POLLOUT, deadline);
}

ssize_t ozma_native_device_recv(const struct ozma_native_device *d,
                                void *output, size_t capacity,
                                int64_t deadline) {
  if (!d || !output) {
    errno = EINVAL;
    return -1;
  }
  uint8_t h[2];
  if (transfer(d, h, sizeof h, POLLIN, deadline) < 0)
    return -1;
  size_t n = ((size_t)h[0] << 8) | h[1];
  if (!ozma_carrier_payload_valid(n) || capacity < n) {
    errno = EMSGSIZE;
    return -1;
  }
  uint8_t tmp[OZMA_CARRIER_MAX_PAYLOAD];
  if (transfer(d, tmp, n, POLLIN, deadline) < 0)
    return -1;
  for (size_t i = 0; i < n; ++i)
    ((uint8_t *)output)[i] = tmp[i];
  return (ssize_t)n;
}
