// Exact model of the pinned llama.cpp flash attention kernel (FP16 keys and
// values, armv8-a NEON path without FP16 vector arithmetic). One query head
// against `nkeys` unmasked keys. Verified bit for bit against the runtime in
// ../exact. `exp_fn` is the single-precision exponential to use: the host
// libm, or ../expf/expf_model.h for the glibc routine the board runs.
#include <math.h>
#include <stdint.h>
#include <string.h>

typedef float (*gqa_exp_fn)(float);
// 1: S = fma(S, ms, vs), as the GCC-built board library does. 0: separate multiply and add.
static int gqa_fused_denominator = 0;

static inline float gqa_h2f(uint16_t h) {                 // binary16 to binary32, exact
    const uint32_t sign = (uint32_t)(h & 0x8000) << 16, e = (h >> 10) & 31, f = h & 1023;
    uint32_t u;
    if (e == 0) {
        if (f == 0) u = sign;
        else { int s = 0; uint32_t m = f; while (!(m & 1024)) { m <<= 1; s++; } u = sign | ((uint32_t)(113 - s) << 23) | ((m & 1023) << 13); }
    } else if (e == 31) u = sign | 0x7f800000u | (f << 13);
    else u = sign | ((e + 112) << 23) | (f << 13);
    float out; memcpy(&out, &u, 4); return out;
}
static inline uint16_t gqa_f2h(float x) {                 // binary32 to binary16, round to nearest even
    uint32_t u; memcpy(&u, &x, 4);
    const uint32_t sign = (u >> 16) & 0x8000; const int32_t e = (int32_t)((u >> 23) & 255) - 127; uint32_t m = u & 0x7fffff;
    if (((u >> 23) & 255) == 255) return (uint16_t)(sign | 0x7c00 | (m ? 0x200 | (m >> 13) : 0));
    if (e > 15) return (uint16_t)(sign | 0x7c00);
    if (e >= -14) {
        uint32_t h = ((uint32_t)(e + 15) << 10) | (m >> 13); const uint32_t rest = m & 0x1fff;
        if (rest > 0x1000 || (rest == 0x1000 && (h & 1))) h++;
        return (uint16_t)(sign | h);
    }
    if (e < -25) return (uint16_t)sign;
    m |= 0x800000; const int shift = -e - 1;                // subnormal result: 14..24 + ... bits dropped
    const uint32_t h = m >> (shift + 0), mask = (1u << shift) - 1, rest = m & mask, halfway = 1u << (shift - 1);
    uint32_t r = h; if (rest > halfway || (rest == halfway && (r & 1))) r++;
    return (uint16_t)(sign | r);
}

// q: D float32 values of one head (already scaled by the graph). keys, values: nkeys rows of D binary16.
// scale: operator parameter. out: D float32 values.
static inline void gqa_head(const float* q, const uint16_t* keys, const uint16_t* values, int nkeys, int D,
                            float scale, gqa_exp_fn exp_fn, float* out) {
    uint16_t qh[1024], acc[1024];
    for (int d = 0; d < D; ++d) { qh[d] = gqa_f2h(q[d]); acc[d] = 0; }
    float S = 0.0f, M = -INFINITY;
    for (int ic = 0; ic < nkeys; ++ic) {
        const uint16_t *kd = keys + (size_t)ic * D, *vd = values + (size_t)ic * D;
        float sum[4][4] = {{0}};
        for (int i = 0; i < D; i += 16)
            for (int j = 0; j < 4; ++j)
                for (int l = 0; l < 4; ++l)
                    sum[j][l] = fmaf(gqa_h2f(kd[i + 4 * j + l]), gqa_h2f(qh[i + 4 * j + l]), sum[j][l]);
        float r[4];
        for (int l = 0; l < 4; ++l) { const float a = sum[0][l] + sum[2][l], b = sum[1][l] + sum[3][l]; r[l] = a + b; }
        float s = (r[0] + r[1]) + (r[2] + r[3]);
        s = s * scale;
        s += 0.0f;                                         // unmasked key: mask value is zero
        const float Mold = M;
        float ms = 1.0f, vs = 1.0f;
        if (s > M) {
            M = s;
            ms = exp_fn(Mold - M);
            for (int d = 0; d < D; ++d) acc[d] = gqa_f2h(gqa_h2f(acc[d]) * ms);
        } else {
            vs = exp_fn(s - M);
        }
        for (int d = 0; d < D; ++d) acc[d] = gqa_f2h(fmaf(gqa_h2f(vd[d]), vs, gqa_h2f(acc[d])));
        const float sm = S * ms;
        S = gqa_fused_denominator ? fmaf(S, ms, vs) : sm + vs;
    }
    const float inv = 1.0f / S;
    for (int d = 0; d < D; ++d) out[d] = gqa_h2f(acc[d]) * inv;
}
