// SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note
#ifndef KV260_GDE1_FFN4_H
#define KV260_GDE1_FFN4_H
#include <linux/types.h>
#include <linux/ioctl.h>
/* Four-port in-place FFN package (gde1-ffn4). The hardware ID, profile ID, operation
 * mask and retirement counts equal the HP2 fused-FFN package (gde1.h, ABI 1), so this
 * interface uses its own node, ABI number, ioctl numbers and structure names. */
#define GD4_DEVICE "/dev/kv260-gemma-decoder-ffn4"
#define GD4_ABI 2U
#define GD4_HW_ID 0x47444501U
#define GD4_ARENAS 7U
#define GD4_LOAD_MAX 1048576U
/* Read-only arenas 1/2/3/6 are loaded with ascending offsets starting at zero.
 * Arenas 4/5 (device state) and 7 (16 reserved bytes) are kernel-private. */
struct gd4_info {
    __u32 abi, id, profile, op_mask, stub_mask, executable, context, load_max;
    __u32 warmup_retire, gather_retire, scratch_bytes, cache_bytes, rope_bytes;
    __u32 required_ops, immutable_mask, loaded_mask, arena_bytes[GD4_ARENAS];
    __u32 approved;
    __u8 geometry_sha256[32], rom_sha256[32];
};
struct gd4_load {
    __u32 arena, offset, bytes, reserved;
    __aligned_u64 src;
};
struct gd4_result {
    __u32 status, has_token, token_id, issued_delta, retired_delta, stale_delta, cycles, last_pc;
};
struct gd4_begin { __u32 epoch, reserved; struct gd4_result result; };
struct gd4_token { __u32 epoch, id, pos, gather; struct gd4_result result; };
struct gd4_quiet { __u32 status, fence, pending, quiescent; };
#define GD4_INFO  _IOR('G',0x40,struct gd4_info)
#define GD4_LOAD  _IOW('G',0x41,struct gd4_load)
#define GD4_BEGIN _IOWR('G',0x42,struct gd4_begin)
#define GD4_TOKEN _IOWR('G',0x43,struct gd4_token)
#define GD4_QUIET _IOR('G',0x44,struct gd4_quiet)
#endif
