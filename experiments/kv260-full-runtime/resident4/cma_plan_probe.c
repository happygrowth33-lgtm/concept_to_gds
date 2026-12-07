// SPDX-License-Identifier: GPL-2.0-only
/* Board-side check of the four-port package's contiguous-memory plan. CPU only: it opens
 * no accelerator device and issues no DMA command. Run as root on the KV260, by the one
 * designated board owner, while no benchmark is running.
 *
 * It takes the seven page-rounded arenas from the reserved CMA heap, largest first, holds
 * them all, touches every page, and reads each page's frame number to confirm one
 * contiguous run that ends below 2 GiB (the driver's 31-bit window). It does not exercise
 * the driver's dma_alloc_coherent() path; only the driver on a released image does.
 *
 * exit 0: all held, contiguous and low.  4: an allocation was refused.
 *      5: frame numbers unreadable (not root).  6: a run is split or reaches 2 GiB. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include "cma_plan.h"
enum { PAGE = 4096, N = sizeof(cma_plan) / sizeof(cma_plan[0]) };

static void memory(const char *phase)
{
    FILE *f = fopen("/proc/meminfo", "r");
    char line[256];

    while (f && fgets(line, sizeof line, f))
        if (!strncmp(line, "CmaFree:", 8) || !strncmp(line, "CmaTotal:", 9) || !strncmp(line, "MemAvailable:", 13))
            printf("memory %s %s", phase, line);
    if (f) fclose(f);
}

int main(void)
{
    int heap = open("/dev/dma_heap/reserved", O_RDWR | O_CLOEXEC), maps = open("/proc/self/pagemap", O_RDONLY | O_CLOEXEC);
    int fd[N], split = 0, unreadable = 0;
    void *map[N];
    unsigned long long total = 0, lowest = ~0ULL, highest = 0;
    unsigned held = 0;

    setvbuf(stdout, NULL, _IOLBF, 0);
    if (heap < 0 || maps < 0 || sysconf(_SC_PAGESIZE) != PAGE) { perror("open reserved heap or pagemap"); return 2; }
    printf("plan geometry=%s regions=%d bytes=%llu\n", CMA_PLAN_GEOMETRY, (int)N, CMA_PLAN_TOTAL);
    memory("before");
    for (unsigned i = 0; i < N; i++) {
        struct dma_heap_allocation_data a = { .len = cma_plan[i].bytes, .fd_flags = O_RDWR | O_CLOEXEC };
        struct dma_buf_sync sync = { .flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_RW };
        unsigned long long pages = cma_plan[i].bytes / PAGE, first = 0, entry;
        int contiguous = 1;

        if (ioctl(heap, DMA_HEAP_IOCTL_ALLOC, &a)) {
            printf("refused arena=%s bytes=%llu errno=%d\n", cma_plan[i].name, cma_plan[i].bytes, errno);
            break;
        }
        fd[i] = a.fd;
        map[i] = mmap(NULL, cma_plan[i].bytes, PROT_READ | PROT_WRITE, MAP_SHARED, a.fd, 0);
        if (map[i] == MAP_FAILED || ioctl(fd[i], DMA_BUF_IOCTL_SYNC, &sync)) { perror("map"); return 2; }
        volatile unsigned char *p = map[i];
        for (unsigned long long k = 0; k < pages; k++) p[k * PAGE] = (unsigned char)(i + k);
        for (unsigned long long k = 0; k < pages; k++) {
            if (p[k * PAGE] != (unsigned char)(i + k)) return 3;
            if (pread(maps, &entry, 8, (off_t)(((uintptr_t)map[i] + k * PAGE) / PAGE * 8)) != 8) return 2;
            entry = (entry >> 63) ? entry & ((1ULL << 55) - 1) : 0;
            if (!k) first = entry;
            if (!entry) { contiguous = -1; break; }
            if (entry != first + k) contiguous = 0;
        }
        sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_RW;
        if (ioctl(fd[i], DMA_BUF_IOCTL_SYNC, &sync)) return 2;
        unsigned long long start = first * PAGE, end = start + cma_plan[i].bytes;
        if (contiguous < 0) unreadable = 1;
        else if (!contiguous || end > (1ULL << 31)) split = 1;
        if (contiguous > 0) { if (start < lowest) lowest = start; if (end > highest) highest = end; }
        printf("held arena=%s bytes=%llu phys=0x%llx..0x%llx contiguous=%d below_2gib=%d\n", cma_plan[i].name,
               cma_plan[i].bytes, start, end, contiguous, contiguous > 0 && end <= (1ULL << 31));
        total += cma_plan[i].bytes;
        held++;
    }
    memory("all_held");
    printf("result held=%u of=%d concurrent_bytes=%llu expected=%llu span=0x%llx..0x%llx frames_readable=%d all_contiguous_below_2gib=%d\n",
           held, (int)N, total, CMA_PLAN_TOTAL, lowest, highest, !unreadable, held == N && !unreadable && !split);
    for (unsigned i = 0; i < held; i++) { munmap(map[i], cma_plan[i].bytes); close(fd[i]); }
    close(heap);
    memory("released");
    return held != N || total != CMA_PLAN_TOTAL ? 4 : unreadable ? 5 : split ? 6 : 0;
}
