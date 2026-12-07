// SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note
#ifndef KV260_PRJ4_H
#define KV260_PRJ4_H
#include <linux/types.h>
#include <linux/ioctl.h>
#define PRJ4_DEVICE "/dev/kv260-projection4"
#define PRJ4_ABI 1U
#define PRJ4_WORKERS 4U
#define PRJ4_LEAF_CAP 0x00040001U
struct prj4_info {
    __u32 abi, workers, max_rows, leaf_cap;
    __aligned_u64 pl_hz;
};
struct prj4_child {
    __u32 first, count, status, cycles;
    __u32 bytes, rows_done, emitted, flags;
    __u32 act_beats, weight_beats, write_bytes, b_responses, write_fault, reserved;
};
struct prj4_job {
    __aligned_u64 weights, activation; /* immutable user sources for this call */
    __u32 rows, blocks, batch, reserved; /* B1 only */
    __u32 launched_mask, completed_mask, valid_mask, reserved2;
    struct prj4_child child[PRJ4_WORKERS];
    __aligned_u64 stage_ns, command_ns;
};
struct prj4_quiet { __u32 status[PRJ4_WORKERS], pending_mask, quiescent; };
#define PRJ4_INFO _IOR('4',0x10,struct prj4_info)
#define PRJ4_SUBMIT _IOWR('4',0x11,struct prj4_job)
#define PRJ4_QUIET _IOR('4',0x12,struct prj4_quiet)
#endif
