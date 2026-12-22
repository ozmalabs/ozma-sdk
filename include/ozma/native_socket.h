#ifndef OZMA_NATIVE_SOCKET_H
#define OZMA_NATIVE_SOCKET_H

/* Linux native datagram interface for the Ozma socket family. */
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#ifdef __linux__
#include <linux/socket.h>
#endif

#ifdef AF_OZMA
#if AF_OZMA != 46
#error "AF_OZMA conflicts with the Ozma local development family number (46)"
#endif
#else
#define AF_OZMA 46
#endif

#define OZMA_MAX_PAYLOAD 1024u
#define OZMA_SOCKET_LEVEL 0x4f5a
#define OZMA_SOCKET_ABI_OPTION 1
#define OZMA_SOCKET_ABI_VALUE UINT32_C(0x4f5a0001)

struct sockaddr_ozma {
  sa_family_t family;
  uint16_t service; /* network byte order; must be nonzero */
  uint8_t node[32]; /* must not be all zero */
};

_Static_assert(sizeof(struct sockaddr_ozma) == 36, "sockaddr_ozma ABI size");

/* host_service is in host byte order. Returns 0 or -1 with errno set. */
static inline int ozma_address(struct sockaddr_ozma *out,
                               const uint8_t node[32], uint16_t host_service) {
  if (!out || !node || !host_service) {
    errno = EINVAL;
    return -1;
  }
  uint8_t any = 0;
  for (size_t i = 0; i < 32; ++i) any |= node[i];
  if (!any) { errno = EINVAL; return -1; }
  out->family = AF_OZMA;
  out->service = (uint16_t)((host_service >> 8) | (host_service << 8));
#if __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
  out->service = host_service;
#endif
  memcpy(out->node, node, sizeof out->node);
  return 0;
}

static inline int ozma__verify(int fd) {
  uint32_t abi = 0;
  socklen_t n = sizeof abi;
  if (getsockopt(fd, OZMA_SOCKET_LEVEL, OZMA_SOCKET_ABI_OPTION, &abi, &n) < 0)
    return -1;
  if (n != sizeof abi || abi != OZMA_SOCKET_ABI_VALUE) {
    errno = EPROTONOSUPPORT;
    return -1;
  }
  return 0;
}

static inline int ozma_socket(void) {
  int fd = socket(AF_OZMA, SOCK_DGRAM | SOCK_CLOEXEC, 0);
  if (fd < 0) return -1;
  if (ozma__verify(fd) < 0) { int e = errno; close(fd); errno = e; return -1; }
  return fd;
}

static inline int ozma_bind(int fd, const struct sockaddr_ozma *addr) {
  if (!addr || addr->family != AF_OZMA) { errno = EINVAL; return -1; }
  if (ozma__verify(fd) < 0) return -1;
  return bind(fd, (const struct sockaddr *)addr, sizeof *addr);
}

static inline ssize_t ozma_send(int fd, const struct sockaddr_ozma *addr,
                                const void *buf, size_t len) {
  if (!addr || addr->family != AF_OZMA || (!buf && len) || len > OZMA_MAX_PAYLOAD) {
    errno = EINVAL; return -1;
  }
  if (ozma__verify(fd) < 0) return -1;
  return sendto(fd, buf, len, 0, (const struct sockaddr *)addr, sizeof *addr);
}

/* Blocking receive. A truncated datagram fails with EMSGSIZE; source is set
 * only for a complete datagram. */
static inline ssize_t ozma_recv(int fd, struct sockaddr_ozma *source,
                                void *buf, size_t cap) {
  if ((!buf && cap) || cap > OZMA_MAX_PAYLOAD) { errno = EINVAL; return -1; }
  if (ozma__verify(fd) < 0) return -1;
  struct sockaddr_ozma from;
  struct iovec iov = { .iov_base = buf, .iov_len = cap };
  struct msghdr msg;
  memset(&msg, 0, sizeof msg);
  msg.msg_name = &from; msg.msg_namelen = sizeof from;
  msg.msg_iov = &iov; msg.msg_iovlen = 1;
  ssize_t got = recvmsg(fd, &msg, MSG_TRUNC);
  if (got < 0) return -1;
  if ((msg.msg_flags & MSG_TRUNC) || (size_t)got > cap) { errno = EMSGSIZE; return -1; }
  if (msg.msg_namelen != sizeof from || from.family != AF_OZMA) { errno = EPROTO; return -1; }
  if (source) *source = from;
  return got;
}

#endif
