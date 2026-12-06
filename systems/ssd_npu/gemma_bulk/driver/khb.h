/* SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note */
#ifndef KHB_UAPI_H
#define KHB_UAPI_H

#include <linux/ioctl.h>
#include <linux/types.h>

#define KHB_DEVICE "/dev/kv260-hp-bench"
#define KHB_ABI_VERSION 1U
#define KHB_DEVICE_ID 0x4b484231U
#define KHC_DEVICE_ID 0x4b484331U

struct khb_info {
    __u32 abi_version;
    __u32 buffer_bytes;
    __u32 device_id;
    __u32 features;
};

struct khb_run {
    __u32 mode;         /* 0 = HP0, 1 = HP0 and HP1 */
    __u32 offset[2];    /* bytes from start of device-owned allocation */
    __u32 length[2];    /* bytes per lane; unused lane must be zero */
    __u32 status;       /* final hardware status */
    __u32 cycles;
    __u32 bytes[2];
    __u32 checksum[2];
    __u32 reserved;     /* input zero */
    __aligned_u64 wall_ns; /* programming through result collection */
};

struct khc_dot {
    __u32 offset;       /* start of one packed 1280-byte row in allocation */
    __u32 cycles;
    __u32 bytes;
    __u32 blocks;
    __u32 checksum;
    __u32 status;
    __s32 partial[80];  /* four partials for each of 20 model blocks */
    __aligned_u64 wall_ns;
};

struct khb_quiescence {
    __u32 status;     /* raw BUSY/DONE/FAULT bits at check */
    __u32 pending;    /* driver has an unretired command */
    __u32 quiescent;  /* no active DMA and no unretired command */
};
#define KHB_PL0_RATE_HZ _IOR('H', 0x44, __u64)
#define KHB_QUIESCENT _IOR('H', 0x43, struct khb_quiescence)
#define KHC_DOT _IOWR('H', 0x42, struct khc_dot)
#define KHB_GET_INFO _IOR('H', 0x40, struct khb_info)
#define KHB_RUN _IOWR('H', 0x41, struct khb_run)
#endif
