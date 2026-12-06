// Included in the pinned ggml-cpu.c on an ARMv8-A Linux build.
#pragma once
#include "kv_gpio.h"
#include "simd-mappings.h"

#if !defined(__aarch64__) || defined(__ARM_FEATURE_DOTPROD) || defined(__ARM_FEATURE_SVE)
#error "Q8D1 reproduces the ARMv8-A NEON fallback reduction"
#endif

static struct bridge gemma_bus;
static uint32_t dot_blocks, dot_rows, expected_rows;
static uint64_t dot_ns;
static int dot_active, check_each_row;

static void dot_abort(const char *reason)
{
    fprintf(stderr, "KV260 Q8D1: %s\n", reason);
    fflush(stderr);
    _Exit(EXIT_FAILURE);
}

static uint32_t dot_csr(int write, unsigned int address, uint32_t value)
{
    unsigned int error;
    uint32_t result = transfer(&gemma_bus, write, address, value, &error);
    if (error)
        dot_abort("CSR transaction failed");
    return result;
}

static uint64_t dot_clock_ns(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        dot_abort("clock_gettime failed");
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static void dot_finish(void)
{
    uint32_t counter = dot_csr(0, 0x44, 0);
    fprintf(stderr, "KV260_DOT tensor=blk.0.attn_q.weight row=0 rows=%u "
            "blocks=%u hardware_blocks=%u row_wall_ns=%" PRIu64 " "
            "verified_rows=%u transfers=%u\n", dot_rows, dot_blocks,
            counter, dot_ns, check_each_row ? dot_rows : 0, gemma_bus.transfers);
    if (counter != dot_blocks || !dot_blocks || dot_rows != expected_rows)
        dot_abort("incomplete hardware work or unexpected decode count");
}

__attribute__((constructor)) static void dot_init(void)
{
    const char *expected = getenv("KV260_DOT_ROWS");
    if (!expected)
        return;
    char *end;
    unsigned long count = strtoul(expected, &end, 10);
    if (*end || !count || count > UINT32_MAX)
        dot_abort("KV260_DOT_ROWS must be a positive integer");
    expected_rows = (uint32_t)count;
    const char *cmd = getenv("KV260_DOT_CMD");
    const char *data = getenv("KV260_DOT_DATA");
    if (!cmd || !data)
        dot_abort("supply both GPIO device paths");
    gemma_bus = open_bridge(cmd, data);
    reset_bridge(&gemma_bus);
    if (dot_csr(0, 0x24, 0) != 0x51384431 || dot_csr(0, 0x44, 0) != 0)
        dot_abort("incorrect firmware ID or nonzero reset counter");
    check_each_row = getenv("KV260_DOT_VERIFY") != NULL;
    dot_active = 1;
    if (atexit(dot_finish))
        dot_abort("could not register hardware work check");
}

static int32x4_t dot_block(const int8_t *x, const int8_t *y)
{
    dot_csr(1, 0x24, 0);
    for (int i = 0; i < 32; i += 4) {
        uint32_t xword, yword;
        memcpy(&xword, x + i, 4);
        memcpy(&yword, y + i, 4);
        dot_csr(1, 0x28, xword);
        dot_csr(1, 0x2c, yword);
    }
    int32_t lane[4];
    for (int i = 0; i < 4; ++i)
        lane[i] = (int32_t)dot_csr(0, 0x30 + 4*i, 0);
    if (check_each_row) {
        int32_t oracle[4] = {0};
        for (int i = 0; i < 32; ++i)
            oracle[(i % 8) / 2] += (int)x[i] * y[i];
        if (memcmp(lane, oracle, sizeof(oracle)) != 0) {
            fprintf(stderr, "block %u PS [%d,%d,%d,%d] PL [%d,%d,%d,%d]\n",
                    dot_blocks, oracle[0], oracle[1], oracle[2], oracle[3],
                    lane[0], lane[1], lane[2], lane[3]);
            dot_abort("integer partial sums differ from scalar oracle");
        }
    }
    ++dot_blocks;
    return vld1q_s32(lane);
}

static float gemma_dot_row(int n, const void *vx, const void *vy)
{
    const block_q8_0 *x = vx, *y = vy;
    if (n != 640)
        dot_abort("unexpected Gemma 270M projection width");
    uint64_t start = dot_clock_ns();
    float32x4_t even = vdupq_n_f32(0), odd = vdupq_n_f32(0);
    for (int i = 0; i < n / QK8_0; i += 2) {
        int32x4_t a = dot_block(x[i].qs, y[i].qs);
        int32x4_t b = dot_block(x[i+1].qs, y[i+1].qs);
        float s0 = GGML_CPU_FP16_TO_FP32(x[i].d) * GGML_CPU_FP16_TO_FP32(y[i].d);
        float s1 = GGML_CPU_FP16_TO_FP32(x[i+1].d) * GGML_CPU_FP16_TO_FP32(y[i+1].d);
        even = vmlaq_n_f32(even, vcvtq_f32_s32(a), s0);
        odd = vmlaq_n_f32(odd, vcvtq_f32_s32(b), s1);
    }
    float result = vaddvq_f32(even) + vaddvq_f32(odd);
    dot_ns += dot_clock_ns() - start;
    ++dot_rows;
    if (check_each_row) {
        float expected;
        ggml_vec_dot_q8_0_q8_0(n, &expected, 0, vx, 0, vy, 0, 1);
        if (memcmp(&expected, &result, sizeof(result)) != 0)
            dot_abort("projection row differs from native CPU Q8_0 kernel");
    }
    return result;
}
