/* SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note */
#ifndef KHH2_UAPI_H
#define KHH2_UAPI_H

#include <linux/ioctl.h>
#include <linux/types.h>

#define KHH2_DEVICE_ID 0x4b484832U
#define KHH2_FEATURES 9U
#define KHH2_PORTS 4U
#define KHH2_MAX_ROWS_PER_PORT 65536U
#define KHH2_HEADER_BYTES 688U
#define KHH2_ROW_BYTES 680U

struct khh2_lane {
    __u32 flags;
    __u32 valid_mask;
    __u32 rows;
    __u32 beats;
    __aligned_u64 checksum; /* online wrapping sum of Q40 row values */
    __u32 id[4]; /* command-global row indices for this lane */
    __aligned_s64 score[4];
};

struct khh2_head {
    __u32 rows;       /* equal even number of rows per port */
    __u32 offset[KHH2_PORTS];  /* offsets inside owned coherent mmap */
    __u32 reserved;   /* must be zero */
    __u32 status;
    __u32 cycles;
    __u32 bytes[KHH2_PORTS];
    __u32 byte_xor[KHH2_PORTS]; /* XOR of 32-bit little-endian DDR words */
    __aligned_u64 wall_ns;
    struct khh2_lane lane[KHH2_PORTS];
};

#define KHH2_HEAD _IOWR('H', 0x46, struct khh2_head)
#endif
