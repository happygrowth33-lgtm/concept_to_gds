// SPDX-License-Identifier: GPL-2.0-only
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include "cma_plan.h"

enum { PAGE = 4096, N = sizeof(cma_plan) / sizeof(cma_plan[0]) };
struct buffer { int fd; void *map; };

static int failure(unsigned slot, const char *operation, int error)
{
    fprintf(stderr, "failure operation=%s slot=%u arena=%s bytes=%llu errno=%d message=%s\n",
            operation, slot, slot < N ? cma_plan[slot].name : "none",
            slot < N ? cma_plan[slot].bytes : 0ULL, error, strerror(error));
    return 1;
}

/* Every page is initialized first. All seven allocations stay live throughout
 * the subsequent verification pass, including the transitions between buffers. */
static int check_buffer(struct buffer *buffer, unsigned slot, int write_pages)
{
    struct dma_buf_sync sync = { .flags = write_pages ? DMA_BUF_SYNC_WRITE : DMA_BUF_SYNC_READ };
    volatile unsigned char *map = buffer->map;
    int failed = 0;
    if (ioctl(buffer->fd, DMA_BUF_IOCTL_SYNC, &sync) < 0)
        return failure(slot, "sync-start", errno); /* DMA_BUF_SYNC_START is zero. */
    for (size_t offset = 0; offset < cma_plan[slot].bytes; offset += PAGE) {
        unsigned char tag = (unsigned char)(0x5b + 17 * slot + offset / PAGE);
        if (write_pages) {
            map[offset] = tag;
        } else if (map[offset] != tag) {
            fprintf(stderr, "mismatch offset=%zu\n", offset);
            failed = failure(slot, "verify", EIO);
            break;
        }
    }
    sync.flags |= DMA_BUF_SYNC_END;
    if (ioctl(buffer->fd, DMA_BUF_IOCTL_SYNC, &sync) < 0)
        failed = failure(slot, "sync-end", errno);
    return failed;
}

int main(void)
{
    struct buffer buffers[N];
    unsigned held = 0, verified = 0, released = 0;
    unsigned long long bytes = 0;
    int failed = 0, heap;

    setvbuf(stdout, NULL, _IOLBF, 0);
    if (sysconf(_SC_PAGESIZE) != PAGE)
        return failure(N, "page-size", EINVAL);
    heap = open("/dev/dma_heap/reserved", O_RDWR | O_CLOEXEC);
    if (heap < 0)
        return failure(N, "open-heap", errno);
    printf("plan geometry=%s regions=%u bytes=%llu page=%u\n",
           CMA_PLAN_GEOMETRY, N, CMA_PLAN_TOTAL, PAGE);
    for (unsigned i = 0; i < N; i++) {
        struct dma_heap_allocation_data request = {
            .len = cma_plan[i].bytes, .fd_flags = O_RDWR | O_CLOEXEC
        };
        if (ioctl(heap, DMA_HEAP_IOCTL_ALLOC, &request) < 0) {
            failed = failure(i, "allocate", errno);
            goto cleanup;
        }
        buffers[i].fd = request.fd;
        held++;
        bytes += request.len;
        buffers[i].map = mmap(NULL, request.len, PROT_READ | PROT_WRITE,
                              MAP_SHARED, request.fd, 0);
        if (buffers[i].map == MAP_FAILED) {
            failed = failure(i, "map", errno);
            goto cleanup;
        }
        printf("held slot=%u arena=%s bytes=%llu\n", i, cma_plan[i].name, cma_plan[i].bytes);
    }
    for (unsigned i = 0; i < N; i++) {
        if ((failed = check_buffer(&buffers[i], i, 1))) goto cleanup;
    }
    for (unsigned i = 0; i < N; i++) {
        if ((failed = check_buffer(&buffers[i], i, 0))) goto cleanup;
        verified++;
    }

cleanup:
    for (unsigned i = 0; i < held; i++) {
        int release_failed = 0;
        if (buffers[i].map != MAP_FAILED && munmap(buffers[i].map, cma_plan[i].bytes) < 0)
            release_failed = failure(i, "unmap", errno);
        if (close(buffers[i].fd) < 0)
            release_failed = failure(i, "close-buffer", errno);
        if (release_failed) failed = 1;
        else released++;
    }
    if (close(heap) < 0)
        failed = failure(N, "close-heap", errno);
    printf("result held=%u requested=%u concurrent_bytes=%llu expected=%llu verified=%u released=%u\n",
           held, N, bytes, CMA_PLAN_TOTAL, verified, released);
    return failed || held != N || bytes != CMA_PLAN_TOTAL || verified != N || released != held;
}
