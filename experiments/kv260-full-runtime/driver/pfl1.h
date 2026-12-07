/* SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note */
#ifndef PFL1_H
#define PFL1_H

#include <linux/ioctl.h>
#include <linux/types.h>

#define PFL1_DEVICE "/dev/kv260-prefill"
#define PFL1_ID 0x50464c31U
#define PFL1_ABI_VERSION 1U
#define PFL1_MAX_ROWS 4096U
#define PFL1_MAX_BATCH 8U
#define PFL1_ACT_STRIDE 688U
#define PFL1_ROW_BYTES 680U

struct pfl1_info {
    __u32 abi_version, device_id, buffer_bytes, reserved;
    __aligned_u64 pl0_ref_hz;
};
struct pfl1_quiescence {
    __u32 status, pending, quiescent, reserved;
};
struct pfl1_stats {
    __u32 status, cycles, bytes, rows_done, emitted, flags, act_beats, weight_beats;
    __u32 result_bytes, result_words; /* successful Q40 bytes and 32-bit PIO reads */
    __aligned_u64 command_ns; /* start doorbell through first terminal observation */
    __aligned_u64 readback_ns; /* terminal observation through counters and Q40 PIO */
    __aligned_u64 kernel_ns; /* admitted request, programming, polling, PIO, copy to user */
    __aligned_u64 user_ioctl_ns; /* filled by pfl1_user.c around ioctl */
};
struct pfl1_run {
    __u32 offset, rows, batch, reserved;
    __u32 row_first, row_count, token_first, token_count;
    __u32 result_capacity; /* number of int64 slots at result_ptr */
    __u32 reserved2;
    __aligned_u64 result_ptr; /* userspace result destination, never passed to PL */
    struct pfl1_stats stats;
};

#define PFL1_DMA_TAG 0x444d4101U
struct pfl1_transfer {
    struct pfl1_run run;
    __u32 dma_mode; /* 0 = aperture reads, 1 = private device-owned DMA output */
    __u32 write_bytes, b_responses, write_fault;
    __aligned_u64 result_copy_ns; /* transfer into compact caller destination */
};
#define PFL1_PRG_TAG 0x50524701U
struct pfl1_projection {
    struct pfl1_transfer transfer;
    __u32 blocks, reserved;
};
#define PFL1_PROJECT _IOWR('P',0x44,struct pfl1_projection)
#define PFL1_TRANSFER _IOWR('P',0x43,struct pfl1_transfer)
#define PFL1_GET_INFO _IOR('P', 0x40, struct pfl1_info)
#define PFL1_RUN _IOWR('P', 0x41, struct pfl1_run)
#define PFL1_QUIESCENT _IOR('P', 0x42, struct pfl1_quiescence)
#endif
