#ifndef OZMA_NATIVE_DEVICE_H
#define OZMA_NATIVE_DEVICE_H

/* Deadline-aware framing over explicitly supplied, already-open ordered FDs.
 * This API never discovers or opens devices. FDs must be nonblocking and
 * exclusively owned for framed I/O. Deadlines are absolute CLOCK_MONOTONIC ms;
 * cancel_fd is optional (-1), and readability cancels the operation. */
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

#include "ozma/native_carrier.h"

enum ozma_native_device_transport {
  OZMA_NATIVE_DEVICE_USB_FUNCTIONFS_BULK = OZMA_CARRIER_USB,
  OZMA_NATIVE_DEVICE_SERIAL = OZMA_CARRIER_SERIAL,
  OZMA_NATIVE_DEVICE_THUNDERBOLT = OZMA_CARRIER_THUNDERBOLT
};

struct ozma_native_device {
  int fd;
  int cancel_fd;
  enum ozma_native_device_transport transport;
};

/* Validate an explicitly preopened ordered transport FD. Does not dup/close. */
int ozma_native_device_init(struct ozma_native_device *device, int fd,
                            int cancel_fd,
                            enum ozma_native_device_transport transport);
/* Send one native_carrier two-byte-length-prefixed payload. */
int ozma_native_device_send(const struct ozma_native_device *device,
                            const void *payload, size_t length,
                            int64_t deadline_ms);
/* Receive one full payload. Returns its length or -1. Output remains untouched
 * unless the complete frame is received; capacity must fit the full frame. */
ssize_t ozma_native_device_recv(const struct ozma_native_device *device,
                                void *output, size_t capacity,
                                int64_t deadline_ms);

#endif
