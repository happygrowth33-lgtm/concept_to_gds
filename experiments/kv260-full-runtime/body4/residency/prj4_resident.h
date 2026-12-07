// SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note
#ifndef KV260_PRJ4_RESIDENT_H
#define KV260_PRJ4_RESIDENT_H
#include "prj4.h"
#define PRJ4_R_SLOTS 126U
#define PRJ4_R_BYTES 106536960U
#define PRJ4_R_LANE_BYTES 26634240U
#define PRJ4_R_MAX_SPIN_US 250U
/* catalog.inc array index, name-sorted (lexical) in model e00cf795... */
struct prj4_r_state {
    __aligned_u64 epoch, load_weight_user_bytes, warm_weight_user_bytes, resident_runs;
    __u32 slots_loaded, sealed;
};
struct prj4_r_load {
    __aligned_u64 epoch, weight;
    __u32 slot, gguf_offset, rows, blocks;
};
struct prj4_r_run {
    __aligned_u64 epoch;
    __u32 slot, spin_us;
    struct prj4_job job; /* fill activation, rows, blocks, batch=1. weights=0. */
    struct prj4_r_state state; /* cumulative counters after accepted command */
};
#define PRJ4_R_BEGIN _IOR('4',0x13,struct prj4_r_state)
#define PRJ4_R_LOAD  _IOW('4',0x14,struct prj4_r_load)
#define PRJ4_R_SEAL  _IOWR('4',0x15,struct prj4_r_state)
#define PRJ4_R_RUN   _IOWR('4',0x16,struct prj4_r_run)
#define PRJ4_R_STATE _IOR('4',0x17,struct prj4_r_state)
/* Owner-file cumulative bytes actually copied from userspace for all weights.
 * Includes partial faults; brackets around a serialized request give its delta. */
#define PRJ4_GET_COPY_TOTAL _IOR('4',0x18,__u64)
#endif
