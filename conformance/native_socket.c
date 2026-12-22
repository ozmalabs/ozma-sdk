/* Host-independent conformance checks for address encoding and wrapper ABI
 * gating. The syscall mocks let this compile on Linux without AF_OZMA support. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include "../include/ozma/native_socket.h"

static int sock_calls, opt_calls, bind_calls, send_calls, recv_calls, close_calls;
static uint32_t mock_abi = UINT32_C(0x4f5a0001);
int socket(int domain, int type, int protocol) {
  ++sock_calls; assert(domain == 46 && type == (SOCK_DGRAM | SOCK_CLOEXEC) && protocol == 0); return 17;
}
int getsockopt(int fd, int level, int option, void *value, socklen_t *len) {
  ++opt_calls; assert(fd == 17 && level == 0x4f5a && option == 1);
  if (*len < sizeof mock_abi) { errno = EINVAL; return -1; }
  memcpy(value, &mock_abi, sizeof mock_abi); *len = sizeof mock_abi; return 0;
}
int close(int fd) { ++close_calls; assert(fd == 17); return 0; }
int bind(int fd, const struct sockaddr *addr, socklen_t len) {
  ++bind_calls; assert(fd == 17 && addr->sa_family == 46 && len == 36); return 0;
}
ssize_t sendto(int fd, const void *buf, size_t len, int flags,
               const struct sockaddr *addr, socklen_t alen) {
  ++send_calls; (void)buf; assert(fd == 17 && len <= 1024 && flags == 0);
  assert(addr->sa_family == 46 && alen == 36); return (ssize_t)len;
}
ssize_t recvmsg(int fd, struct msghdr *msg, int flags) {
  ++recv_calls; assert(fd == 17 && flags == MSG_TRUNC);
  struct sockaddr_ozma *from = msg->msg_name;
  memset(from, 0, sizeof *from); from->family = 46; from->service = 0x3412;
  from->node[0] = 1; msg->msg_namelen = sizeof *from;
  if (msg->msg_iov[0].iov_len < 3) { msg->msg_flags = MSG_TRUNC; return 3; }
  memcpy(msg->msg_iov[0].iov_base, "abc", 3); msg->msg_flags = 0; return 3;
}

int main(void) {
  uint8_t node[32] = {1};
  struct sockaddr_ozma a;
  assert(sizeof a == 36);
  assert(ozma_address(&a, node, 0x1234) == 0);
  assert(a.family == 46 && a.service == 0x3412 && a.node[0] == 1);
  assert(ozma_address(&a, node, 0) == -1 && errno == EINVAL);
  memset(node, 0, sizeof node);
  assert(ozma_address(&a, node, 1) == -1 && errno == EINVAL);
  node[31] = 0x80;
  assert(ozma_address(&a, node, 0x1234) == 0);

  int fd = ozma_socket(); assert(fd == 17 && opt_calls == 1);
  assert(ozma_bind(fd, &a) == 0 && bind_calls == 1);
  assert(ozma_send(fd, &a, "x", 1) == 1 && send_calls == 1);
  char out[4]; struct sockaddr_ozma from;
  assert(ozma_recv(fd, &from, out, sizeof out) == 3 && !memcmp(out, "abc", 3));
  assert(from.family == 46 && from.node[0] == 1);
  assert(ozma_recv(fd, &from, out, 2) == -1 && errno == EMSGSIZE);

  mock_abi = 0;
  int before = opt_calls;
  assert(ozma_send(fd, &a, "x", 1) == -1 && errno == EPROTONOSUPPORT);
  assert(opt_calls == before + 1 && send_calls == 1);
  before = close_calls;
  assert(ozma_socket() == -1 && errno == EPROTONOSUPPORT);
  assert(close_calls == before + 1);
  return 0;
}
