/* SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note */
#ifndef KHH_UAPI_H
#define KHH_UAPI_H
#include <linux/ioctl.h>
#include <linux/types.h>

#define KHH_DEVICE_ID 0x4b484831U
#define KHH_MAX_ROWS_PER_PORT 131072U
#define KHH_HEADER_BYTES 688U
#define KHH_ROW_BYTES 680U

struct khh_lane {
    __u32 flags;      /* bit 0 overflow, bit 1 nonfinite */
    __u32 valid_mask;
    __u32 rows;
    __u32 beats;
    __aligned_u64 checksum; /* wrapping sum of signed Q40 row values */
    __u32 id[4];     /* global within this command; lower ID wins ties */
    __aligned_s64 score[4]; /* signed units of 2^-40 */
};

struct khh_head {
    __u32 rows;       /* input: equal even row count per port */
    __u32 offset[2];  /* input: byte offsets in owned coherent mmap */
    __u32 reserved;   /* input: must be zero */
    __u32 status;
    __u32 cycles;
    __u32 bytes[2];
    __u32 byte_xor[2]; /* XOR of every 32-bit word per stream */
    __aligned_u64 wall_ns;
    struct khh_lane lane[2];
};

#define KHH_HEAD _IOWR('H', 0x45, struct khh_head)
#endif
