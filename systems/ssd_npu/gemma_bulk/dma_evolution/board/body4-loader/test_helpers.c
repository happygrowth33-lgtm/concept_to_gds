// SPDX-License-Identifier: GPL-2.0-only
/* Link both helpers with --wrap; no device access takes place in this test. */
#include "prj4.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int smoke_main(void), quiet_main(void);
static int read_only, busy, pending, corrupt_counter, corrupt_row;
static int64_t result[8];

int __wrap_open(const char *path, int flags, ...)
{
    assert(!strcmp(path, PRJ4_DEVICE));
    assert((flags & O_ACCMODE) == (read_only ? O_RDONLY : O_RDWR));
    return 99;
}
int __wrap_close(int fd) { assert(fd == 99); return 0; }
uid_t __wrap_geteuid(void) { return 1000; }
int __wrap_ioctl(int fd, unsigned long req, ...)
{
    va_list ap;
    va_start(ap, req);
    void *arg = va_arg(ap, void *);
    va_end(ap);
    assert(fd == 99);
    if (req == PRJ4_INFO) {
        *(struct prj4_info *)arg = (struct prj4_info){1,4,4096,PRJ4_LEAF_CAP,100000000};
        return 0;
    }
    if (req == PRJ4_QUIET) {
        struct prj4_quiet *q = arg;
        q->pending_mask = pending;
        q->status[3] = busy;
        q->quiescent = 1; /* inconsistent on purpose; user guard must reject */
        return 0;
    }
    assert(!read_only && req == PRJ4_SUBMIT);
    struct prj4_job *j = arg;
    if (j->batch != 1) { errno = EINVAL; return -1; }
    assert(j->rows == 8 && j->blocks == 20);
    const uint8_t *act = (void *)(uintptr_t)j->activation;
    const uint8_t *w = (void *)(uintptr_t)j->weights;
    for (unsigned r = 0; r < 8; r++) {
        int64_t sum = 0;
        for (unsigned b = 0; b < j->blocks; b++) {
            const uint8_t *x = act + b*34, *y = w + (r*j->blocks+b)*34;
            assert(x[0] == 0 && y[0] == 0 && x[1] == 0x3c && y[1] == 0x3c);
            for (unsigned i = 2; i < 34; i++) sum += (int8_t)x[i] * (int8_t)y[i];
        }
        result[r] = sum * (INT64_C(1) << 40);
    }
    j->valid_mask = j->completed_mask = j->launched_mask = 15;
    for (unsigned p=0; p<4; p++) j->child[p]=(struct prj4_child){
        .first=p*2,.count=2,.status=2,.cycles=12,.bytes=2048,.rows_done=2,.emitted=2,
        .act_beats=43,.weight_beats=85,.write_bytes=16,.b_responses=1};
    if (corrupt_counter) j->child[3].b_responses=0;
    return 0;
}
ssize_t __wrap_read(int fd, void *dst, size_t len)
{
    assert(fd == 99 && len == sizeof(result));
    if (corrupt_row) result[5] = result[4];
    memcpy(dst, result, len);
    return len;
}
int main(void)
{
    read_only=1;
    assert(!quiet_main());
    busy=1; assert(quiet_main()==1); busy=0;
    pending=4; assert(quiet_main()==1); pending=0;
    read_only=0;
    assert(!smoke_main());
    corrupt_counter=1; assert(smoke_main()==1); corrupt_counter=0;
    corrupt_row=1; assert(smoke_main()==1);
    puts("PASS read-only guard, busy/pending rejection, reference dot, missing write response and swapped row");
}
