/* SPDX-License-Identifier: MIT */
#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include "pfl1_user.h"

static uint64_t elapsed_ns(struct timespec start, struct timespec end)
{
    return ((uint64_t)(end.tv_sec-start.tv_sec)*1000000000ULL) + end.tv_nsec-start.tv_nsec;
}

int pfl1_open(struct pfl1_context *ctx)
{
    int e;
    if (!ctx) { errno=EINVAL; return -1; }
    *ctx=(struct pfl1_context){ .fd=-1 };
    ctx->fd=open(PFL1_DEVICE, O_RDWR | O_CLOEXEC);
    if (ctx->fd<0) return -1;
    if (ioctl(ctx->fd,PFL1_GET_INFO,&ctx->info)<0) goto fail;
    if (ctx->info.abi_version!=PFL1_ABI_VERSION || ctx->info.device_id!=PFL1_ID ||
        !ctx->info.buffer_bytes || !ctx->info.pl0_ref_hz) { errno=EPROTO; goto fail; }
    ctx->buffer=mmap(NULL,ctx->info.buffer_bytes,PROT_READ|PROT_WRITE,MAP_SHARED,ctx->fd,0);
    if (ctx->buffer==MAP_FAILED) { ctx->buffer=NULL; goto fail; }
    return 0;
fail:
    e=errno;
    close(ctx->fd); ctx->fd=-1;
    errno=e;
    return -1;
}

void pfl1_close(struct pfl1_context *ctx)
{
    if (!ctx) return;
    if (ctx->buffer) munmap(ctx->buffer,ctx->info.buffer_bytes);
    if (ctx->fd>=0) close(ctx->fd);
    *ctx=(struct pfl1_context){ .fd=-1 };
}

int pfl1_run(struct pfl1_context *ctx, struct pfl1_run *r)
{
    struct timespec start,end;
    int ret,saved;
    if (!ctx || ctx->fd<0 || !ctx->buffer || !r) { errno=EINVAL; return -1; }
    memset(&r->stats,0,sizeof(r->stats));
    if (clock_gettime(CLOCK_MONOTONIC_RAW,&start)<0) return -1;
    ret=ioctl(ctx->fd,PFL1_RUN,r);
    saved=errno;
    if (clock_gettime(CLOCK_MONOTONIC_RAW,&end)<0) return -1;
    r->stats.user_ioctl_ns=elapsed_ns(start,end);
    errno=saved;
    return ret;
}
