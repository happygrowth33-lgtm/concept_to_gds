// SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note
#ifndef KV260_SPN1_H
#define KV260_SPN1_H
#include <linux/types.h>
#include <linux/ioctl.h>

#define SPN_DEVICE "/dev/kv260-spn"
#define SPN_TAG 0x53504e01U
#define SPN_PRG_TAG 0x50524701U
#define SPN_DMA_TAG 0x444d4101U
#define SPN_BASE_TAG 0x50464c31U
#define SPN_MAX_ROWS 4096U
#define SPN_MAX_BATCH 8U
#define SPN_FULL_BYTES 106536960U
#define SPN_STREAM_BYTES (9U << 20)
#define SPN_MAX_TENSORS 126U

struct spn_info {
    __u32 tag, prg_tag, activation_bytes, weight_bytes;
    __u32 resident_bytes, output_bytes, max_tensors, reserved;
    __aligned_u64 pl_hz;
};
struct spn_load {
    __aligned_u64 src, handle;
    __u32 rows, blocks, resident_only, resident;
};
struct spn_submit {
    __aligned_u64 handle, activation;
    __u32 rows, blocks, batch, reserved;
    __u32 cycles, act_bytes, weight_bytes, out_bytes;
    __u32 responses, flags, rows_done, emitted;
};
struct spn_quiet { __u32 status, pending, quiescent, reserved; };
#define SPN_INFO _IOR('P',0x45,struct spn_info)
#define SPN_LOAD _IOWR('P',0x46,struct spn_load)
#define SPN_SUBMIT _IOWR('P',0x47,struct spn_submit)
#define SPN_QUIET _IOR('P',0x48,struct spn_quiet)
#endif
