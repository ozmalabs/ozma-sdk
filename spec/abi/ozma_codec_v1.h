/* SPDX-License-Identifier: MIT */
/*
 * Ozma BPF frame mapping codec ABI, revision 1.
 * Normative companion to spec/prose/protocol/bpf-frame-mapping-v1.md.
 * Codec objects are compiled against this header; hosts implement it.
 */
#ifndef OZMA_CODEC_V1_H
#define OZMA_CODEC_V1_H

#ifndef __ksym
#define __ksym __attribute__((section(".ksyms")))
#endif

typedef unsigned char ozma_u8;
typedef unsigned short ozma_u16;
typedef unsigned int ozma_u32;
typedef unsigned long long ozma_u64;
typedef int ozma_s32;

#define OZMA_CODEC_ABI 1

/* Return codes. Programs return OZMA_OK or a nonzero code. */
#define OZMA_OK      0
#define OZMA_EINVAL  1  /* bad argument, handle or range */
#define OZMA_EBUSY   2  /* carrier full or sequence lead limit reached; from
                           encode: payload not fully consumed, offer again */
#define OZMA_ENOSPC  3  /* frame, retention or reassembly bound exceeded */
#define OZMA_EPERM   4  /* not allowed: wrong direction or flow, duplicate frame,
                           reset or abandoned stream, or no flush program */

/* ozma_encode_ctx.mode and ozma_deliver mode */
#define OZMA_MODE_STREAM  1  /* ordered octets at an offset; reliable on an
                                ordered-stream carrier, or when retained */
#define OZMA_MODE_MESSAGE 2  /* one whole message, delivered at most once, unordered */

/* ozma_flush_ctx.event */
#define OZMA_EV_TIMER   1  /* a timer set with ozma_flush_after expired */
#define OZMA_EV_GIVE_UP 2  /* the host gave up retransmitting (flow, seq) */
#define OZMA_EV_WRITABLE 3 /* the carrier can accept frames again after OZMA_EBUSY */

/* ozma_flow_param keys; all values are unsigned 64-bit */
#define OZMA_P_MTU            1
#define OZMA_P_MAX_FRAME      2
#define OZMA_P_ROLE           3  /* 1 initiator, 2 responder */
#define OZMA_P_FLOWS          4
#define OZMA_P_REVISION       5  /* edge contract revision */
#define OZMA_P_HEADER_BYTES   6  /* rendered header size */
#define OZMA_P_TAG_BYTES      7  /* AEAD tag size */
#define OZMA_P_LARGEST_ACKED  8  /* per send flow; UINT64_MAX before any ack,
                                    while the seal lead limit counts from 0 */
#define OZMA_P_REASSEMBLY_FREE 9 /* this side's free receive reassembly octets;
                                    the send queue is bounded separately */

/* Reset code for host-originated resets after a failed invocation. Codecs
 * pass it to ozma_stream_reset only to relay a peer reset that carried it. */
#define OZMA_RESET_CODEC_FAILURE 0xffffffffu
/* Host reset of one stream whose octets exceeded the reassembly bound. */
#define OZMA_RESET_FLOW_CONTROL  0xfffffffeu

/* Opaque handles. Valid only within the invocation that produced them. */
struct ozma_payload;
struct ozma_body;
struct ozma_sealed;
struct ozma_plain;

/* Program contexts. Read-only to the codec. */
struct ozma_encode_ctx {
	struct ozma_payload *payload;
	ozma_u64 stream_off;   /* OZMA_MODE_STREAM only, else 0 */
	ozma_u32 len;
	ozma_u32 stream;
	ozma_u8 mode;
	ozma_u8 fin;           /* OZMA_MODE_STREAM: last octets of the stream */
	ozma_u8 reset;         /* local consumer or host reset this stream; len is 0 */
	ozma_u8 pad;
	ozma_u32 reset_code;
};

struct ozma_decode_ctx {
	struct ozma_plain *plain;
	ozma_u64 seq;
	ozma_u32 len;
	ozma_u16 flow;
	ozma_u8 duplicate;     /* datagram carriers only: frame already seen; no deliver */
	ozma_u8 pad;
};

struct ozma_flush_ctx {
	ozma_u64 seq;          /* OZMA_EV_GIVE_UP only */
	ozma_u16 flow;         /* OZMA_EV_GIVE_UP only */
	ozma_u8 event;
	ozma_u8 pad[5];
};

/* This context ABI uses 64-bit BPF pointers, including in userspace. */
#if defined(__cplusplus) && __cplusplus >= 201103L
#define OZMA_ABI_ASSERT static_assert
#elif defined(__cplusplus)
#define OZMA_ABI_JOIN_(a, b) a##b
#define OZMA_ABI_JOIN(a, b) OZMA_ABI_JOIN_(a, b)
#define OZMA_ABI_ASSERT(condition, message) \
    typedef char OZMA_ABI_JOIN(ozma_abi_assert_, __LINE__)[(condition) ? 1 : -1]
#else
#define OZMA_ABI_ASSERT _Static_assert
#endif
OZMA_ABI_ASSERT(sizeof(void *) == 8, "Ozma codec ABI requires 64-bit pointers");
OZMA_ABI_ASSERT(sizeof(struct ozma_encode_ctx) == 32, "Ozma encode context size");
OZMA_ABI_ASSERT(__builtin_offsetof(struct ozma_encode_ctx, stream_off) == 8, "Ozma encode offset");
OZMA_ABI_ASSERT(sizeof(struct ozma_decode_ctx) == 24, "Ozma decode context size");
OZMA_ABI_ASSERT(__builtin_offsetof(struct ozma_decode_ctx, seq) == 8, "Ozma decode offset");
OZMA_ABI_ASSERT(sizeof(struct ozma_flush_ctx) == 16, "Ozma flush context size");
#undef OZMA_ABI_ASSERT
#undef OZMA_ABI_JOIN
#undef OZMA_ABI_JOIN_

/*
 * Operations, exposed as BTF external functions (Linux kfuncs). dst and src
 * point to program stack or map value memory of at least len octets.
 */
extern ozma_s32 ozma_payload_read(struct ozma_payload *p, ozma_u32 off,
				  void *dst, ozma_u32 len) __ksym;
/* Returns NULL for a flow this side does not send on. */
extern struct ozma_body *ozma_body_new(ozma_u16 flow) __ksym;
extern ozma_s32 ozma_body_write(struct ozma_body *b, const void *src,
				ozma_u32 len) __ksym;
extern ozma_s32 ozma_body_append(struct ozma_body *b, struct ozma_payload *p,
				 ozma_u32 off, ozma_u32 len) __ksym;
extern void ozma_body_drop(struct ozma_body *b) __ksym;
/* Always consumes b. On failure returns NULL, sets *err and assigns no
 * sequence number. */
extern struct ozma_sealed *ozma_seal(struct ozma_body *b, ozma_s32 *err) __ksym;
/* Always consumes s, whatever it returns. */
extern ozma_s32 ozma_emit(struct ozma_sealed *s) __ksym;
extern ozma_s32 ozma_retain(struct ozma_sealed *s) __ksym;
/* Consumes s without sending and releases any retained copy. */
extern void ozma_sealed_drop(struct ozma_sealed *s) __ksym;
extern ozma_s32 ozma_ack(ozma_u16 flow, ozma_u64 seq) __ksym;
/* Releases a retained frame without an acknowledgement; no retransmission. */
extern ozma_s32 ozma_retained_drop(ozma_u16 flow, ozma_u64 seq) __ksym;
extern ozma_s32 ozma_plain_read(struct ozma_plain *p, ozma_u32 off,
				void *dst, ozma_u32 len) __ksym;
/* Where delivered octets go. BPF calls take at most five arguments. */
struct ozma_deliver_to {
	ozma_u64 stream_off;   /* OZMA_MODE_STREAM only, else 0 */
	ozma_u32 stream;
	ozma_u8 mode;
	ozma_u8 fin;
	ozma_u8 pad[2];
};

extern ozma_s32 ozma_deliver(struct ozma_plain *p, ozma_u32 off, ozma_u32 len,
			     const struct ozma_deliver_to *to) __ksym;
/* Marks the first len payload octets sent, for an encode returning OZMA_EBUSY. */
extern ozma_s32 ozma_payload_consume(struct ozma_payload *p, ozma_u32 len) __ksym;
/* Ends a stream locally after a peer reset or lost octets (for example on
 * OZMA_EV_GIVE_UP). Does not trigger a reset encode call. */
extern ozma_s32 ozma_stream_reset(ozma_u32 stream, ozma_u32 code) __ksym;
extern ozma_s32 ozma_flush_after(ozma_u32 microseconds) __ksym;
extern ozma_s32 ozma_flow_param(ozma_u16 flow, ozma_u32 key,
				ozma_u64 *value) __ksym;

#endif
