/* SPDX-License-Identifier: MIT */
/* Compile check: every codec ABI operation must be callable from BPF. */
#include "ozma_codec_v1.h"

__attribute__((section("ozma/encode")))
int encode(struct ozma_encode_ctx *c)
{
	ozma_u8 buf[16];
	ozma_s32 err = 0;
	ozma_u64 v = 0;
	struct ozma_body *b;
	struct ozma_sealed *s;

	if (ozma_payload_read(c->payload, 0, buf, sizeof(buf)))
		return OZMA_EINVAL;
	b = ozma_body_new(0);
	if (!b)
		return OZMA_EPERM;
	if (ozma_body_write(b, buf, sizeof(buf)) ||
	    ozma_body_append(b, c->payload, 0, c->len)) {
		ozma_body_drop(b);
		return OZMA_EINVAL;
	}
	s = ozma_seal(b, &err);
	if (!s)
		return err;
	if (ozma_retain(s)) {
		ozma_sealed_drop(s);
		return OZMA_ENOSPC;
	}
	ozma_flow_param(0, OZMA_P_REASSEMBLY_FREE, &v);
	if (ozma_emit(s) == OZMA_EBUSY) {
		ozma_payload_consume(c->payload, c->len / 2);
		return OZMA_EBUSY;
	}
	return OZMA_OK;
}

__attribute__((section("ozma/decode")))
int decode(struct ozma_decode_ctx *c)
{
	struct ozma_deliver_to to = { .stream = 0, .mode = OZMA_MODE_STREAM };
	ozma_u8 buf[8];

	if (ozma_plain_read(c->plain, 0, buf, sizeof(buf)))
		return OZMA_EINVAL;
	/* Compile-only: a real codec acks a send flow with a number it parsed
	 * from the body, not the inbound flow and sequence. */
	ozma_ack(0, 0);
	return ozma_deliver(c->plain, 8, c->len - 8, &to);
}

__attribute__((section("ozma/flush")))
int flush(struct ozma_flush_ctx *c)
{
	if (c->event == OZMA_EV_GIVE_UP) {
		ozma_retained_drop(c->flow, c->seq);
		ozma_stream_reset(0, OZMA_RESET_CODEC_FAILURE);
	}
	return ozma_flush_after(1000);
}
