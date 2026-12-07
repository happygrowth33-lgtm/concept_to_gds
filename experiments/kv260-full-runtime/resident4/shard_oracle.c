// SPDX-License-Identifier: GPL-2.0-only
/* Recompute Q8_0 row scores from the byte span one HP port reads and compare them,
 * bit for bit, with scores captured from the native Cortex-A53 llama.cpp kernel.
 *
 * The arithmetic is written from the ARMv8.0 NEON kernel's observable order and
 * shares no code with the RTL or its test bench: per 32-value block, four int32
 * lanes each take byte pairs (2j, 2j+1) of every group of eight; the lanes are
 * converted to binary32, multiplied by the rounded product of the two block scales
 * and added, unfused, to one of two accumulators chosen by block parity; each
 * accumulator is reduced pairwise and the two are added.
 *
 * usage: shard_oracle ARENA CAPTURE PLAN GGUF|- [FLIP_LINE]
 * PLAN rows: label arena_offset bytes K rows_total row0 rows batch act_offset out_offset gguf_offset
 * Build with -ffp-contract=off; the product is also stored before the add so it cannot fuse. */
#define _FILE_OFFSET_BITS 64
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static float half(const uint8_t *p)
{
    uint16_t h = (uint16_t)(p[0] | p[1] << 8);
    uint32_t sign = (uint32_t)(h >> 15) << 31, e = (h >> 10) & 31, m = h & 1023, bits;
    float f;

    if (e == 31)
        bits = sign | 0x7f800000u | m << 13;
    else if (e)
        bits = sign | (e + 112) << 23 | m << 13;
    else if (!m)
        bits = sign;
    else {
        e = 113;
        while (!(m & 1024)) { m <<= 1; e--; }
        bits = sign | e << 23 | (m & 1023) << 13;
    }
    memcpy(&f, &bits, 4);
    return f;
}

static float score(const uint8_t *w, const uint8_t *a, unsigned blocks)
{
    float acc[2][4] = {{0}};
    volatile float product;

    for (unsigned b = 0; b < blocks; b++, w += 34, a += 34) {
        int32_t lane[4] = {0};
        float scale = half(w) * half(a);

        for (unsigned i = 0; i < 32; i++)
            lane[(i & 7) >> 1] += (int8_t)w[2 + i] * (int8_t)a[2 + i];
        for (unsigned j = 0; j < 4; j++) {
            product = (float)lane[j] * scale;
            acc[b & 1][j] = acc[b & 1][j] + product;
        }
    }
    return ((acc[0][0] + acc[0][1]) + (acc[0][2] + acc[0][3])) +
           ((acc[1][0] + acc[1][1]) + (acc[1][2] + acc[1][3]));
}

static void fetch(FILE *f, long long offset, void *dst, size_t n, const char *what)
{
    if (fseeko(f, offset, SEEK_SET) || fread(dst, 1, n, f) != n) {
        fprintf(stderr, "short read of %s at %lld\n", what, offset);
        exit(2);
    }
}

int main(int argc, char **argv)
{
    if (argc < 5) return 2;
    FILE *arena = fopen(argv[1], "rb"), *capture = fopen(argv[2], "rb"), *plan = fopen(argv[3], "r");
    FILE *gguf = strcmp(argv[4], "-") ? fopen(argv[4], "rb") : NULL;
    long flip = argc > 5 ? atol(argv[5]) : -1, line = 0;
    char label[64];
    long long arena_offset, act_offset, out_offset, gguf_offset;
    unsigned bytes, K, rows_total, row0, rows, batch;
    unsigned long long compared = 0, wrong = 0, shard_bytes = 0, source_equal = 0, bad_lines = 0;

    if (!arena || !capture || !plan || (strcmp(argv[4], "-") && !gguf)) { perror("open"); return 2; }
    while (fscanf(plan, "%63s %lld %u %u %u %u %u %u %lld %lld %lld", label, &arena_offset, &bytes, &K,
                  &rows_total, &row0, &rows, &batch, &act_offset, &out_offset, &gguf_offset) == 11) {
        unsigned blocks = K / 32, stride = blocks * 34;
        unsigned long long before = wrong;

        if (K % 64 || bytes != rows * stride || row0 + rows > rows_total) { fprintf(stderr, "bad plan row %s\n", label); return 2; }
        uint8_t *w = malloc(bytes), *src = malloc(bytes), *act = malloc((size_t)batch * stride);
        float *want = malloc((size_t)batch * rows_total * 4);
        if (!w || !src || !act || !want) return 2;
        fetch(arena, arena_offset, w, bytes, "arena shard");
        if (gguf) {
            fetch(gguf, gguf_offset, src, bytes, "checkpoint");
            if (!memcmp(w, src, bytes)) source_equal++;
            else { fprintf(stderr, "%s differs from the checkpoint bytes\n", label); wrong++; }
        }
        if (line == flip) w[2 + 17] ^= 1;
        fetch(capture, act_offset, act, (size_t)batch * stride, "activation");
        fetch(capture, out_offset, want, (size_t)batch * rows_total * 4, "native scores");
        for (unsigned t = 0; t < batch; t++)
            for (unsigned r = 0; r < rows; r++) {
                float got = score(w + (size_t)r * stride, act + (size_t)t * stride, blocks);
                compared++;
                wrong += memcmp(&got, &want[(size_t)t * rows_total + row0 + r], 4) != 0;
            }
        if (wrong != before) bad_lines++;
        shard_bytes += bytes;
        free(w); free(src); free(act); free(want);
        line++;
    }
    printf("{\"plan_rows\": %ld, \"shard_bytes_read\": %llu, \"shards_equal_to_checkpoint\": %llu, "
           "\"scores_compared\": %llu, \"score_mismatches\": %llu, \"shards_with_mismatch\": %llu}\n",
           line, shard_bytes, source_equal, compared, wrong, bad_lines);
    return wrong ? 1 : 0;
}
