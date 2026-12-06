// Included by ggml-cpu.c in the pinned ARMv8-A backend.
#pragma once
#include <dlfcn.h>
#include <errno.h>
#include <inttypes.h>
#include <time.h>
#include "simd-mappings.h"

#if !defined(__aarch64__) || defined(__ARM_FEATURE_DOTPROD) || defined(__ARM_FEATURE_SVE)
#error "KHC1 uses the ARMv8-A fallback accumulator order"
#endif

typedef int (*khc_driver_fn)(const void *, const void *, int32_t *);
static khc_driver_fn khc_driver;
static int khc_verify;
static const char *khc_names[] = {"warmup", "prefill", "decode"};
static struct { unsigned rows, verified; uint64_t ns; char tensor[GGML_MAX_NAME]; int64_t k, n; } khc_phases[3];

static void khc_fail(const char *why) {
    fprintf(stderr, "KHC1_FAIL %s\n", why);
    fflush(stderr);
    _Exit(EXIT_FAILURE);
}
static uint64_t khc_now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &t)) khc_fail("clock");
    return (uint64_t)t.tv_sec*1000000000 + t.tv_nsec;
}
static void khc_finish(void) {
    const unsigned expected[] = {1, 1, 15};
    for (int i = 0; i < 3; ++i) {
        fprintf(stderr, "KHC1_HOOK phase=%s tensor=%s K=%" PRId64 " N=%" PRId64 " row=0 rows=%u blocks=%u verified_rows=%u wall_ns=%" PRIu64 "\n",
                khc_names[i], khc_phases[i].tensor, khc_phases[i].k, khc_phases[i].n, khc_phases[i].rows, 20*khc_phases[i].rows, khc_phases[i].verified, khc_phases[i].ns);
        if (khc_phases[i].rows != expected[i]) khc_fail("wrong count of consumed LM-head rows");
    }
}
__attribute__((constructor)) static void khc_init(void) {
    const char *active = getenv("KHC_ENABLE");
    if (!active || !strcmp(active, "0")) return;
    if (strcmp(active, "1")) khc_fail("KHC_ENABLE must be 0 or 1");
    const char *verify = getenv("KHC_VERIFY");
    if (verify && strcmp(verify, "0") && strcmp(verify, "1")) khc_fail("KHC_VERIFY must be 0 or 1");
    khc_verify = verify && !strcmp(verify, "1");
    khc_driver = (khc_driver_fn)dlsym(RTLD_DEFAULT, "khc_dot_raw");
    if (!khc_driver) khc_fail("missing khc_dot_raw in LD_PRELOAD");
    if (atexit(khc_finish)) khc_fail("cannot register completion check");
}
static float khc_row(const struct ggml_tensor *src0, const void *vx, const void *vy) {
    const block_q8_0 *x = vx, *y = vy;
    const char *name = getenv("KHC_PHASE");
    int phase = 0;
    while (phase < 3 && (!name || strcmp(name, khc_names[phase]))) ++phase;
    if (phase == 3) khc_fail("missing or invalid client phase");
    if (!khc_phases[phase].rows) {
        snprintf(khc_phases[phase].tensor, sizeof(khc_phases[phase].tensor), "%s", src0->name);
        khc_phases[phase].k = src0->ne[0];
        khc_phases[phase].n = src0->ne[1];
    }
    const uint64_t start = khc_now();
    int32_t part[20][4];
    int rc = khc_driver(vx, vy, &part[0][0]);
    if (rc) {
        fprintf(stderr, "KHC1_DRIVER_ERROR rc=%d errno=%d\n", rc, errno);
        khc_fail("driver command");
    }
    float32x4_t sum[2] = {vdupq_n_f32(0), vdupq_n_f32(0)};
    for (int i = 0; i < 20; ++i) {
        if (khc_verify) {
            int32_t ref[4] = {0};
            for (int j = 0; j < 32; ++j) ref[(j%8)/2] += (int)x[i].qs[j] * y[i].qs[j];
            if (memcmp(ref, part[i], sizeof(ref))) khc_fail("integer partial mismatch");
        }
        float scale = GGML_CPU_FP16_TO_FP32(x[i].d) * GGML_CPU_FP16_TO_FP32(y[i].d);
        sum[i%2] = vmlaq_n_f32(sum[i%2], vcvtq_f32_s32(vld1q_s32(part[i])), scale);
    }
    float result = vaddvq_f32(sum[0]) + vaddvq_f32(sum[1]);
    if (khc_verify) {
        float ref;
        ggml_vec_dot_q8_0_q8_0(640, &ref, 0, vx, 0, vy, 0, 1);
        if (memcmp(&ref, &result, sizeof(ref))) khc_fail("native logit mismatch");
        ++khc_phases[phase].verified;
    }
    khc_phases[phase].ns += khc_now()-start;
    ++khc_phases[phase].rows;
    return result;
}
