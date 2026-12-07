// SPDX-License-Identifier: GPL-2.0-only
#include "prj4.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

enum { rows = 8, blocks = 20, block_bytes = 34 };
static int fixture(int fd)
{
    uint8_t a[blocks][block_bytes] = {0}, w[rows][blocks][block_bytes] = {0};
    int64_t output[rows] = {0};
    const int vals[rows] = {-4, 1, -3, 2, -2, 3, -1, 4};
    struct prj4_job j = {.weights = (uintptr_t)w, .activation = (uintptr_t)a,
                         .rows = rows, .blocks = blocks, .batch = 1};

    for (unsigned b = 0; b < blocks; b++) {
        a[b][1] = 0x3c; /* binary16 +1.0, little endian */
        a[b][2+b] = 1;
        for (unsigned r = 0; r < rows; r++) {
            w[r][b][1] = 0x3c;
            w[r][b][2+b] = (uint8_t)vals[r];
        }
    }
    struct prj4_job invalid = j;
    invalid.batch = 2;
    errno = 0;
    if (ioctl(fd, PRJ4_SUBMIT, &invalid) != -1 || errno != EINVAL) {
        fprintf(stderr, "invalid batch accepted or unexpected error\n"); return 1;
    }
    if (ioctl(fd, PRJ4_SUBMIT, &j)) { perror("submit eight-row fixture"); return 1; }
    if (j.launched_mask != 15 || j.completed_mask != 15 || j.valid_mask != 15) {
        fprintf(stderr, "four-worker completion mismatch\n"); return 1;
    }
    if (read(fd, output, sizeof(output)) != (ssize_t)sizeof(output)) {
        perror("read fixture rows"); return 1;
    }
    for (unsigned p = 0; p < 4; p++) {
        const struct prj4_child *c = &j.child[p];
        if (c->first != 2*p || c->count != 2 || c->status != 2 || !c->cycles ||
            c->flags || c->write_fault || c->emitted != 2 || c->rows_done != 2 ||
            c->act_beats != 43 || c->weight_beats != 85 || c->bytes != 2048 ||
            c->write_bytes != 16 || c->b_responses != 1) {
            fprintf(stderr, "worker %u counter mismatch\n", p); return 1;
        }
        for (unsigned r = 2*p; r < 2*p+2; r++) {
            int64_t expected = (int64_t)vals[r] * blocks * (INT64_C(1) << 40);
            if (output[r] != expected) {
                fprintf(stderr, "row %u got %" PRId64 " expected %" PRId64 "\n",
                        r, output[r], expected); return 1;
            }
        }
        printf("{\"fixture\":\"prj4-q40\",\"worker\":%u,\"first\":%u,\"rows\":2,"
               "\"q40\":[%" PRId64 ",%" PRId64 "],\"bytes_read\":%u,"
               "\"bytes_written\":%u,\"b_responses\":%u,\"cycles\":%u}\n",
               p, c->first, output[2*p], output[2*p+1], c->bytes, c->write_bytes,
               c->b_responses, c->cycles);
    }
    return 0;
}
int main(void)
{
    if (!geteuid()) { fputs("requires unprivileged user\n", stderr); return 2; }
    int fd = open(PRJ4_DEVICE, O_RDWR | O_CLOEXEC);
    if (fd < 0) { perror("open projection4"); return 2; }
    int rc = fixture(fd);
    return close(fd) ? 2 : rc;
}
