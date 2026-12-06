/* SPDX-License-Identifier: GPL-2.0-only
 * Target-side boundary tests. No valid PL command is submitted.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include "khb.h"

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "line %d failed: %s, errno=%d\n", __LINE__, #expr, errno); \
    exit(1); \
} } while (0)

_Static_assert(sizeof(struct khb_info) == 16, "info ABI");
_Static_assert(sizeof(struct khb_run) == 56, "run ABI");
_Static_assert(sizeof(struct khc_dot) == 352, "dot ABI");

static void rejected(int fd, struct khb_run bad)
{
    CHECK(ioctl(fd, KHB_RUN, &bad) == -1 && errno == EINVAL);
}

int main(void)
{
    struct khb_info i = {};
    struct khc_dot dot = {};
    void *buffer;
    struct khb_run read_only = {};
    int fd = open(KHB_DEVICE, O_RDONLY | O_CLOEXEC);

    CHECK(fd >= 0);
    CHECK(ioctl(fd, KHB_RUN, &read_only) == -1 && errno == EBADF);
    CHECK(close(fd) == 0);
    fd = open(KHB_DEVICE, O_RDWR | O_CLOEXEC);

    CHECK(fd >= 0);
    CHECK(ioctl(fd, KHB_GET_INFO, &i) == 0 && i.abi_version == KHB_ABI_VERSION);
    CHECK(i.buffer_bytes >= 1U << 20);
    CHECK(open(KHB_DEVICE, O_RDWR) == -1 && errno == EBUSY);
    rejected(fd, (struct khb_run){ .length = {0, 0} });
    rejected(fd, (struct khb_run){ .mode = 2, .length = {1280, 0} });
    rejected(fd, (struct khb_run){ .offset = {1, 0}, .length = {16, 0} });
    rejected(fd, (struct khb_run){ .length = {15, 0} });
    rejected(fd, (struct khb_run){ .length = {16, 0}, .reserved = 1 });
    rejected(fd, (struct khb_run){ .offset = {0xfffffff0U, 0}, .length = {32, 0} });
    rejected(fd, (struct khb_run){ .offset = {i.buffer_bytes, 0}, .length = {16, 0} });
    rejected(fd, (struct khb_run){ .length = {16,16} });
    rejected(fd, (struct khb_run){ .mode = 1, .length = {16,0} });
    rejected(fd, (struct khb_run){ .mode = 1, .offset = {0, 16}, .length = {32,32} });
    rejected(fd, (struct khb_run){ .mode = 1, .offset = {16, 0}, .length = {32,32} });
    dot.offset = i.buffer_bytes - 16;
    CHECK(ioctl(fd, KHC_DOT, &dot) == -1 &&
          errno == (i.device_id == KHC_DEVICE_ID ? EINVAL : EOPNOTSUPP));
    CHECK(mmap(NULL, i.buffer_bytes, PROT_READ, MAP_SHARED, fd, sysconf(_SC_PAGESIZE)) == MAP_FAILED);
    CHECK(mmap(NULL, i.buffer_bytes, PROT_READ, MAP_PRIVATE, fd, 0) == MAP_FAILED);
    CHECK(mmap(NULL, sysconf(_SC_PAGESIZE), PROT_READ, MAP_SHARED, fd, 0) == MAP_FAILED);
    buffer = mmap(NULL, i.buffer_bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    CHECK(buffer != MAP_FAILED);
    CHECK(close(fd) == 0);
    CHECK(open(KHB_DEVICE, O_RDWR) == -1 && errno == EBUSY);
    CHECK(munmap(buffer, i.buffer_bytes) == 0);
    fd = open(KHB_DEVICE, O_RDWR | O_CLOEXEC);
    CHECK(fd >= 0 && close(fd) == 0);
    puts("PASS: invalid range/compute requests, mmap and session lifetime");
    return 0;
}
