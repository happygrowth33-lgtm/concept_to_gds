// SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note
#ifndef KV260_GDE1_H
#define KV260_GDE1_H
#include <linux/types.h>
#include <linux/ioctl.h>
#define GDE_DEVICE "/dev/kv260-gemma-decoder"
#define GDE_ABI 1U
#define GDE_ID 0x47444501U
#define GDE_ARENAS 7U
#define GDE_LOAD_MAX 1048576U
#define GDE_Q40_OPS 0x0000fffeU
/* Immutable arenas 1/2/3/6/7 use ascending offsets starting at zero.
 * Mutable arenas 4/5 are kernel-private; data is never mapped to userspace. */
struct gde_info {
    __u32 abi, id, profile, op_mask, stub_mask, executable, context, load_max;
    __u32 warmup_retire, gather_retire, scratch_bytes, cache_bytes, rope_bytes;
    __u32 required_ops, immutable_mask, loaded_mask, arena_bytes[GDE_ARENAS];
    __u32 reserved;
};
struct gde_load {
    __u32 arena, offset, bytes, reserved;
    __aligned_u64 src;
};
struct gde_result {
    __u32 status, has_token, token_id, issued_delta, retired_delta, stale_delta, cycles, last_pc;
};
struct gde_begin { __u32 epoch, reserved; struct gde_result result; };
struct gde_token { __u32 epoch, id, pos, gather; struct gde_result result; };
struct gde_quiet { __u32 status, fence, pending, quiescent; };
#define GDE_INFO  _IOR('G',0x20,struct gde_info)
#define GDE_LOAD  _IOW('G',0x21,struct gde_load)
#define GDE_BEGIN _IOWR('G',0x22,struct gde_begin)
#define GDE_TOKEN _IOWR('G',0x23,struct gde_token)
#define GDE_QUIET _IOR('G',0x24,struct gde_quiet)
#endif
