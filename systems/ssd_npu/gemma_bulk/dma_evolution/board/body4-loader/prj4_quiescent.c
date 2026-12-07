// SPDX-License-Identifier: GPL-2.0-only
#include "prj4.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <unistd.h>

/* Guard process has no write permission. PRJ4_QUIET retires only already
 * drained markers. Any remaining pending marker makes reconfiguration fail. */
int main(void)
{
    struct prj4_info info = {0};
    struct prj4_quiet q = {0};
    unsigned int busy = 0;
    int fd = open(PRJ4_DEVICE, O_RDONLY | O_CLOEXEC);
    if (fd < 0 || ioctl(fd, PRJ4_INFO, &info) || ioctl(fd, PRJ4_QUIET, &q)) {
        perror("inspect projection4");
        if (fd >= 0) close(fd);
        return 2;
    }
    if (close(fd)) { perror("close projection4"); return 2; }
    for (unsigned int i = 0; i < PRJ4_WORKERS; ++i) {
        if (q.status[i] & ~7U) return 2;
        if (q.status[i] & 1U) busy |= 1U << i;
    }
    int abi_ok = info.abi == PRJ4_ABI && info.workers == 4 &&
                 info.max_rows == 4096 && info.leaf_cap == PRJ4_LEAF_CAP && info.pl_hz;
    int safe = abi_ok && q.quiescent == 1 && q.pending_mask == 0 && busy == 0;
    printf("{\"device\":\"prj4\",\"abi\":%u,\"workers\":%u,\"pl0_ref_hz\":%llu,"
           "\"status\":[%u,%u,%u,%u],\"busy_mask\":%u,\"pending_mask\":%u,"
           "\"driver_quiescent\":%u,\"safe_to_unbind\":%s}\n", info.abi,
           info.workers, (unsigned long long)info.pl_hz, q.status[0], q.status[1],
           q.status[2], q.status[3], busy, q.pending_mask, q.quiescent, safe ? "true" : "false");
    return safe ? 0 : 1;
}
