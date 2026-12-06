/* Build on the target with: cc -O2 -std=c11 -Wall -Wextra -Werror bw.c -o bw */
#define _POSIX_C_SOURCE 200809L
#include "driver/khb.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define HEAD_BYTES UINT32_C(178257920)
#define ROUNDS 3U

struct window {
    uint32_t bytes;
    uint32_t half_xor[2];
};

struct sample {
    struct khb_run cmd;
    uint32_t expect[2];
    uint64_t issue_ns, check_ns;
    int syscall_error;
    bool pass;
};

static uint64_t now_ns(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) {
        perror("clock_gettime");
        exit(EXIT_FAILURE);
    }
    return (uint64_t)t.tv_sec * UINT64_C(1000000000) + (uint64_t)t.tv_nsec;
}

/* Distinct reproducible data by absolute word position across the allocation. */
static uint32_t pattern(uint32_t i)
{
    uint32_t x = i + UINT32_C(0x4b484231);
    x = (x ^ (x >> 16)) * UINT32_C(0x85ebca6b);
    x = (x ^ (x >> 13)) * UINT32_C(0xc2b2ae35);
    return x ^ (x >> 16);
}

static struct window oracle(uint32_t bytes)
{
    struct window w = {.bytes = bytes};
    uint32_t words = bytes / sizeof(uint32_t);
    for (uint32_t i = 0; i < words; ++i)
        w.half_xor[i >= words / 2] ^= pattern(i);
    if (!w.half_xor[0] || !w.half_xor[1] || w.half_xor[0] == w.half_xor[1]) {
        fputs("degenerate lane checksum for this window\n", stderr);
        exit(EXIT_FAILURE);
    }
    return w;
}

static int run_pass(int fd, uint32_t mode, unsigned round_id, uint64_t hz,
                    const struct window *whole, const struct window *tail)
{
    uint32_t n = HEAD_BYTES / whole->bytes + (tail->bytes != 0);
    struct sample *samples = calloc(n, sizeof *samples);
    if (!samples) { perror("calloc"); return -1; }
    bool ok = true;
    uint32_t used = 0;
    uint64_t issue_ns = 0, driver_ns = 0, check_ns = 0, cycles = 0, verified = 0;
    uint64_t start = now_ns();
    for (uint32_t i = 0; i < n; ++i) {
        const struct window *w = (i + 1 == n && tail->bytes) ? tail : whole;
        struct sample *s = &samples[i];
        struct khb_run *c = &s->cmd;
        c->mode = mode;
        c->length[0] = mode ? w->bytes / 2 : w->bytes;
        c->offset[1] = mode ? w->bytes / 2 : 0;
        c->length[1] = c->offset[1];
        s->expect[0] = mode ? w->half_xor[0] : (w->half_xor[0] ^ w->half_xor[1]);
        s->expect[1] = mode ? w->half_xor[1] : 0;
        uint64_t t0 = now_ns();
        int rc = ioctl(fd, KHB_RUN, c);
        s->syscall_error = rc < 0 ? errno : 0;
        uint64_t t1 = now_ns();
        s->issue_ns = t1 - t0;
        s->pass = rc == 0 && (c->status & 7U) == 2U && c->cycles != 0 &&
                  c->bytes[0] == (mode ? w->bytes / 2 : w->bytes) &&
                  c->bytes[1] == (mode ? w->bytes / 2 : 0) &&
                  c->checksum[0] == s->expect[0] && c->checksum[1] == s->expect[1];
        s->check_ns = now_ns() - t1;
        used++;
        if (!s->pass) { ok = false; break; }
        verified += (uint64_t)c->bytes[0] + c->bytes[1];
        issue_ns += s->issue_ns;
        driver_ns += c->wall_ns;
        cycles += c->cycles;
        check_ns += s->check_ns;
    }
    uint64_t wall_ns = now_ns() - start;
    /* Defer all printing until after the timed and verified pass. */
    for (uint32_t i = 0; i < used; ++i) {
        const struct sample *s = &samples[i];
        const struct khb_run *c = &s->cmd;
        printf("{\"event\":\"command\",\"round\":%u,\"mode\":%u,\"index\":%u,"
               "\"offset\":[%u,%u],\"length\":[%u,%u],\"bytes\":[%u,%u],"
               "\"expected_xor\":[%u,%u],\"actual_xor\":[%u,%u],"
               "\"status\":%u,\"cycles\":%u,\"driver_ns\":%" PRIu64 ","
               "\"ioctl_ns\":%" PRIu64 ",\"check_ns\":%" PRIu64 ","
               "\"errno\":%d,\"pass\":%s}\n",
               round_id, mode, i, c->offset[0], c->offset[1], c->length[0], c->length[1],
               c->bytes[0], c->bytes[1], s->expect[0], s->expect[1],
               c->checksum[0], c->checksum[1], c->status, c->cycles, (uint64_t)c->wall_ns,
               s->issue_ns, s->check_ns, s->syscall_error, s->pass ? "true" : "false");
    }
    free(samples);
    if (!ok || verified != HEAD_BYTES || !wall_ns || !issue_ns || !driver_ns || !cycles) {
        fprintf(stderr, "round %u mode %u failed after %u/%u commands\n", round_id, mode, used, n);
        return -1;
    }
    printf("{\"event\":\"pass\",\"round\":%u,\"warmup\":%s,\"mode\":%u,"
           "\"logical_bytes\":%" PRIu64 ",\"unique_bytes\":%u,\"commands\":%u,"
           "\"cycles\":%" PRIu64 ",\"ioctl_ns\":%" PRIu64 ",\"driver_ns\":%" PRIu64 ","
           "\"check_ns\":%" PRIu64 ",\"pass_wall_ns\":%" PRIu64 ","
           "\"verified_wall_GB_s\":%.8f,\"ioctl_GB_s\":%.8f,\"hw_bytes_per_cycle\":%.8f,"
           "\"hw_GB_s\":",
           round_id, round_id ? "false" : "true", mode, verified, whole->bytes, n,
           cycles, issue_ns, driver_ns, check_ns, wall_ns, (double)verified / wall_ns,
           (double)verified / issue_ns, (double)verified / cycles);
    if (hz) printf("%.8f", (double)verified / cycles * hz / 1.0e9);
    else printf("null");
    puts("}");
    return 0;
}

int main(int argc, char **argv)
{
    uint64_t hz = 0;
    if (argc != 1) {
        char *end = NULL;
        if (argc != 3 || strcmp(argv[1], "--clock-hz") || argv[2][0] < '1' || argv[2][0] > '9') {
            fprintf(stderr, "usage: %s [--clock-hz MEASURED_HZ]\n", argv[0]); return 2;
        }
        errno = 0;
        hz = strtoull(argv[2], &end, 10);
        if (errno || *end || !hz || hz > UINT64_C(1000000000)) {
            fputs("invalid measured PL clock frequency\n",stderr); return 2;
        }
    }
    int fd = open(KHB_DEVICE, O_RDWR | O_CLOEXEC);
    if (fd < 0) { perror(KHB_DEVICE); return 1; }
    struct khb_info info = {0};
    if (ioctl(fd, KHB_GET_INFO, &info) < 0) { perror("KHB_GET_INFO"); close(fd); return 1; }
    bool recognized = (info.device_id == KHB_DEVICE_ID && info.features == 1) ||
                      (info.device_id == KHC_DEVICE_ID && info.features == 3);
    if (info.abi_version != KHB_ABI_VERSION || !recognized ||
        info.buffer_bytes < 4096 || info.buffer_bytes % 32) {
        fputs("incompatible HP benchmark ABI or allocation\n", stderr); close(fd); return 1;
    }
    uint32_t *mem = mmap(NULL, info.buffer_bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (mem == MAP_FAILED) { perror("mmap coherent buffer"); close(fd); return 1; }
    uint32_t unique = info.buffer_bytes < HEAD_BYTES ? info.buffer_bytes : HEAD_BYTES;
    uint64_t start = now_ns();
    for (uint32_t i = 0; i < unique / sizeof(*mem); ++i) mem[i] = pattern(i);
    uint64_t fill_ns = now_ns() - start;
    start = now_ns();
    struct window whole = oracle(unique), tail = {0};
    if (HEAD_BYTES % unique) tail = oracle(HEAD_BYTES % unique);
    uint64_t oracle_ns = now_ns() - start;
    printf("{\"event\":\"setup\",\"abi\":%u,\"id\":%u,\"features\":%u,"
           "\"total_bytes\":%u,\"allocation_bytes\":%u,\"unique_bytes\":%u,"
           "\"full_window_reads_per_pass\":%u,\"tail_bytes\":%u,\"fill_ns\":%" PRIu64 ","
           "\"oracle_ns\":%" PRIu64 ",\"caller_clock_hz\":",
           info.abi_version, info.device_id, info.features, HEAD_BYTES, info.buffer_bytes,
           unique, HEAD_BYTES / unique, HEAD_BYTES % unique, fill_ns, oracle_ns);
    if (hz) printf("%" PRIu64, hz); else printf("null");
    puts("}");
    int result = 0;
    for (unsigned r = 0; r <= ROUNDS && !result; ++r) {
        /* Warm both modes, then single/dual, dual/single, single/dual. */
        uint32_t first = r == 2;
        if (run_pass(fd, first, r, hz, &whole, &tail) ||
            run_pass(fd, first ^ 1U, r, hz, &whole, &tail)) result = 1;
    }
    if (munmap(mem, info.buffer_bytes) || close(fd)) { perror("close buffer"); return 1; }
    return result;
}
