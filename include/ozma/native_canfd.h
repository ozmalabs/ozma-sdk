#ifndef OZMA_NATIVE_CANFD_H
#define OZMA_NATIVE_CANFD_H

/* Ordered, bounded fragmentation of native_carrier sealed records over CAN FD.
 * One stream instance is required per direction and peer. */
#include "ozma/native_carrier.h"
#include <string.h>

#ifdef __linux__
#include <linux/can.h>
#endif

#define OZMA_CANFD_MAX_DATA 64u
#define OZMA_CANFD_HEADER 14u
#define OZMA_CANFD_MAX_CHUNK 50u
#define OZMA_CANFD_MAX_FRAMES 23u
#define OZMA_CANFD_TEST_ID 0x575u
#define OZMA_CANFD_MAX_WIRE 64u

struct ozma_canfd_rx {
  uint32_t next_sequence;
  uint16_t total, offset;
  uint8_t active;
  uint8_t record[OZMA_CARRIER_MAX_PAYLOAD];
};

/* Encode one frame from a sealed carrier record. sequence starts at one;
 * offset is the exact byte offset. Returns wire length, or -1. */
ssize_t ozma_canfd_encode(uint32_t sequence, uint16_t offset,
                          const void *record, size_t record_len,
                          uint8_t wire[OZMA_CANFD_MAX_WIRE]);
void ozma_canfd_rx_init(struct ozma_canfd_rx *rx, uint32_t first_sequence);
/* Input is a Linux CAN FD wire data area and its actual dlc-decoded length.
 * Returns 1 only on complete record, 0 for accepted partial, -1 on error.
 * No caller output is touched unless a full record has been validated. */
int ozma_canfd_rx_feed(struct ozma_canfd_rx *rx, uint32_t sequence,
                       const void *wire, size_t wire_len, void *out,
                       size_t capacity, size_t *record_len);

#ifdef __linux__
/* fd must already be a bound CAN_RAW socket with CAN FD enabled. These
 * functions do not create, bind, configure, or close it. */
int ozma_canfd_write_frame(int fd, uint32_t sequence, uint16_t offset,
                           const void *record, size_t record_len);
ssize_t ozma_canfd_read_frame(int fd, struct canfd_frame *frame);
#endif

#endif
