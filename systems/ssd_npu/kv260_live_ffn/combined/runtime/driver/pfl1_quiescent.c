/* SPDX-License-Identifier: GPL-2.0-only */
#include <fcntl.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include "pfl1.h"
int main(void)
{
    struct pfl1_quiescence q={0};
    struct pfl1_info i={0};
    int fd=open(PFL1_DEVICE,O_RDONLY|O_CLOEXEC);
    if (fd<0) { perror("PFL1 exclusive open"); return 2; }
    if (ioctl(fd,PFL1_GET_INFO,&i)<0 || i.device_id!=PFL1_ID ||
        ioctl(fd,PFL1_QUIESCENT,&q)<0) { perror("PFL1 identity/quiescence"); close(fd); return 2; }
    close(fd);
    printf("{\"device_id\":%u,\"pl0_ref_hz\":%llu,\"buffer_bytes\":%u,\"status\":%u,\"pending\":%u,\"quiescent\":%u}\n",
        i.device_id,(unsigned long long)i.pl0_ref_hz,i.buffer_bytes,q.status,q.pending,q.quiescent);
    return q.quiescent==1 ? 0 : 1;
}
