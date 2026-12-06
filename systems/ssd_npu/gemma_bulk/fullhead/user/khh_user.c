/* Host transport for the KHH1 full-vocabulary scan. See KHH1.md HH-1..6. */
#define _POSIX_C_SOURCE 200809L
#include "../driver/khh.h"
#include "../khh_user.h"
#include "../../driver/khb.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "KHH1 uses little-endian GGUF Q8_0 and 32-bit bus words"
#endif
enum {
    PORTS = 2, K = 640, ROWS = 2 * KHH_MAX_ROWS_PER_PORT,
    ACTIVATION_BYTES = 680, WEIGHTS_PER_PORT = KHH_MAX_ROWS_PER_PORT * KHH_ROW_BYTES,
    SPAN = KHH_HEADER_BYTES + WEIGHTS_PER_PORT, TOTAL = PORTS * SPAN
};
_Static_assert(TOTAL == 178259296U && SPAN % 16 == 0, "unexpected DMA layout");
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static int fd = -1;
static uint8_t *buffer;
static const void *weight_identity;
static uint32_t buffer_bytes, weight_xor[PORTS];
static uint64_t staging_ns;
static const char *phase_name[] = {"warmup", "prefill", "decode"};
static struct counters {
    uint64_t calls, bytes, rows, cycles, ioctl_ns, driver_ns, flagged_calls;
} totals[3];

static uint64_t now_ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static uint32_t xor_words(const uint8_t *bytes, size_t size) {
    uint32_t value = 0;
    for (size_t i = 0; i < size; i += 4) {
        uint32_t word;
        memcpy(&word, bytes + i, sizeof(word));
        value ^= word;
    }
    return value;
}

static int stage(const uint8_t *weights, unsigned int phase) {
    if (buffer) {
        if (weights == weight_identity) return 0;
        errno = ESTALE;
        return -1;
    }
    if (phase != 0) { errno = EPROTO; return -1; }
    const uint64_t start = now_ns();
    int device = open(KHB_DEVICE, O_RDWR | O_CLOEXEC);
    if (device < 0) return -1;
    struct khb_info info = {0};
    if (ioctl(device, KHB_GET_INFO, &info)) goto fail;
    if (info.abi_version != KHB_ABI_VERSION || info.device_id != KHH_DEVICE_ID ||
        (info.features & 5U) != 5U) { errno = ENODEV; goto fail; }
    if (info.buffer_bytes < TOTAL) { errno = ENOSPC; goto fail; }
    void *map = mmap(NULL, info.buffer_bytes, PROT_READ | PROT_WRITE, MAP_SHARED, device, 0);
    if (map == MAP_FAILED) goto fail;
    buffer = map;
    fd = device;
    buffer_bytes = info.buffer_bytes;
    for (unsigned int i = 0; i < PORTS; ++i) {
        const uint8_t *src = weights + i * WEIGHTS_PER_PORT;
        memset(buffer + i * SPAN, 0, KHH_HEADER_BYTES);
        memcpy(buffer + i * SPAN + KHH_HEADER_BYTES, src, WEIGHTS_PER_PORT);
        weight_xor[i] = xor_words(src, WEIGHTS_PER_PORT);
    }
    weight_identity = weights;
    staging_ns = now_ns() - start;
    return 0;
fail: {
    int cause = errno;
    close(device);
    errno = cause;
    return -1;
}
}

/* Overflow/nonfinite flags invalidate the shortlist and require caller-side fallback.
 * The DMA byte, beat and row checks remain mandatory even for flagged commands. */
static int validate(const struct khh_head *r, uint32_t header_xor) {
    if (r->status != 2 || !r->cycles || !r->wall_ns || r->reserved ||
        r->rows != KHH_MAX_ROWS_PER_PORT || r->offset[0] || r->offset[1] != SPAN) return -1;
    for (unsigned int port = 0; port < PORTS; ++port) {
        const struct khh_lane *l = &r->lane[port];
        if (r->bytes[port] != SPAN || r->byte_xor[port] != (weight_xor[port] ^ header_xor) ||
            l->rows != KHH_MAX_ROWS_PER_PORT || l->beats != SPAN/16 ||
            (l->valid_mask & ~15U) || (l->flags & ~3U)) return -1;
        if (l->flags) continue;
        if (l->valid_mask != 15U) return -1;
        uint32_t base = port*KHH_MAX_ROWS_PER_PORT;
        for (unsigned int k = 0; k < 4; ++k) {
            if (l->id[k] < base || l->id[k] >= base + KHH_MAX_ROWS_PER_PORT) return -1;
            if (k && (l->score[k] > l->score[k-1] ||
                (l->score[k] == l->score[k-1] && l->id[k] <= l->id[k-1]))) return -1;
            for (unsigned int j = 0; j < k; ++j)
                if (l->id[j] == l->id[k]) return -1;
        }
    }
    return 0;
}

int khh_head_raw(const void *weights_q8, uint32_t rows, uint32_t k,
                 const void *activation_q8, struct khh_reply *reply) {
    if (!weights_q8 || !activation_q8 || !reply || rows != ROWS || k != K) {
        errno = EINVAL; return -1;
    }
    const char *name = getenv("KHH_PHASE");
    unsigned int phase = 0;
    while (phase < 3 && (!name || strcmp(name, phase_name[phase]))) ++phase;
    if (phase == 3) { errno = EPROTO; return -1; }
    uint8_t header[KHH_HEADER_BYTES] = {0};
    memcpy(header, activation_q8, ACTIVATION_BYTES);
    uint32_t header_xor = xor_words(header, sizeof(header));
    memset(reply, 0, sizeof(*reply));
    struct khh_head result = {.rows = KHH_MAX_ROWS_PER_PORT, .offset = {0, SPAN}};
    pthread_mutex_lock(&lock);
    int rc = stage(weights_q8, phase);
    if (rc) goto done;
    for (unsigned int port = 0; port < PORTS; ++port)
        memcpy(buffer + port * SPAN, header, sizeof(header));
    uint64_t start = now_ns();
    rc = ioctl(fd, KHH_HEAD, &result);
    const int ioctl_errno = errno;
    uint64_t elapsed = now_ns() - start;
    const int flagged = (result.lane[0].flags | result.lane[1].flags) != 0;
    if (rc == -1 && ioctl_errno == ERANGE && flagged) {
        /* A completed transfer with arithmetic flags contains usable transport counters. */
        rc = 0;
    } else if (rc) {
        errno = ioctl_errno;
        goto done;
    } else if (flagged) {
        errno = EPROTO; rc = -1; goto done;
    }
    if (validate(&result, header_xor)) { rc = -1; errno = EIO; goto done; }
    for (unsigned int port = 0; port < PORTS; ++port) {
        const struct khh_lane *l = &result.lane[port];
        reply->flags[port] = l->flags;
        reply->top_valid[port] = l->valid_mask;
        reply->rows_done[port] = l->rows;
        reply->beats_in[port] = l->beats;
        for (unsigned int j = 0; j < 4; ++j) {
            reply->id[4*port+j] = l->id[j];
            reply->score_q40[4*port+j] = l->score[j];
        }
    }
    struct counters *c = &totals[phase];
    ++c->calls; c->bytes += (uint64_t)result.bytes[0] + result.bytes[1];
    c->rows += result.lane[0].rows + result.lane[1].rows;
    c->cycles += result.cycles; c->ioctl_ns += elapsed; c->driver_ns += result.wall_ns;
    c->flagged_calls += (result.lane[0].flags | result.lane[1].flags) != 0;
done: {
    int saved = errno;
    if (rc) fprintf(stderr,"KHH_DMA_ERROR phase=%s errno=%d status=%u bytes0=%u bytes1=%u\n",
                    phase_name[phase], saved, result.status, result.bytes[0], result.bytes[1]);
    pthread_mutex_unlock(&lock);
    errno = saved;
    return rc;
}
}

__attribute__((destructor)) static void finish(void) {
    if (!buffer) return;
    fprintf(stderr,"KHH_STAGE unique_weight_bytes=%u layout_bytes=%u allocated_bytes=%u staging_ns=%" PRIu64
            " weight_xor0=%08" PRIx32 " weight_xor1=%08" PRIx32 "\n",
            PORTS*WEIGHTS_PER_PORT,TOTAL,buffer_bytes,staging_ns,weight_xor[0],weight_xor[1]);
    for (unsigned int i = 0; i < 3; ++i) {
        const struct counters *c = &totals[i];
        fprintf(stderr,"KHH_DMA phase=%s calls=%" PRIu64 " bytes=%" PRIu64 " rows=%" PRIu64
                " macs=%" PRIu64 " ops=%" PRIu64 " cycles=%" PRIu64 " ioctl_ns=%" PRIu64
                " driver_ns=%" PRIu64 " flagged_calls=%" PRIu64 "\n",phase_name[i],c->calls,
                c->bytes,c->rows,c->rows*K,c->rows*K*2,c->cycles,c->ioctl_ns,c->driver_ns,c->flagged_calls);
    }
    munmap(buffer, buffer_bytes);
    close(fd);
}
