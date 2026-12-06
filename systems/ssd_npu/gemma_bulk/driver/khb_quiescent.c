/* SPDX-License-Identifier: GPL-2.0-only */
#include <fcntl.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include "khb.h"

int main(void)
{
    struct khb_quiescence q = {};
    __u64 hz = 0;
    int fd = open(KHB_DEVICE, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        perror("open exclusive HP device");
        return 2;
    }
    if (ioctl(fd, KHB_PL0_RATE_HZ, &hz) < 0 || ioctl(fd, KHB_QUIESCENT, &q) < 0) {
        perror("read HP quiescence");
        close(fd);
        return 2;
    }
    close(fd);
    printf("{\"status\":%u,\"pending\":%u,\"quiescent\":%u,\"pl0_ref_hz\":%llu}\n",
           q.status, q.pending, q.quiescent, (unsigned long long)hz);
    return q.quiescent == 1 ? 0 : 1;
}
