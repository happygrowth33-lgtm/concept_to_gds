/* Independent Dense Golden Reference for 4Q / 1KV Scaled Dot-Product Attention.
 *
 * Compiled strictly with: clang -O2 -ffp-contract=off -fno-fast-math
 * Derived directly from the dense mathematical specification without tiling.
 */

#include <float.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static inline float ref_fp16_to_f32(uint16_t h) {
    uint32_t sign = ((uint32_t)(h & 0x8000u)) << 16;
    uint32_t exp  = (h >> 10) & 0x1Fu;
    uint32_t mant = h & 0x03FFu;
    uint32_t bits;

    if (exp == 0u) {
        if (mant == 0u) {
            bits = sign;
        } else {
            uint32_t e32 = 127u - 14u;
            while ((mant & 0x0400u) == 0u) {
                mant <<= 1;
                e32 -= 1u;
            }
            mant &= 0x03FFu;
            bits = sign | (e32 << 23) | (mant << 13);
        }
    } else if (exp == 31u) {
        if (mant == 0u) {
            bits = sign | 0x7F800000u;
        } else {
            bits = sign | 0x7FC00000u | (mant << 13);
        }
    } else {
        bits = sign | ((exp + 112u) << 23) | (mant << 13);
    }

    float out;
    memcpy(&out, &bits, sizeof(float));
    return out;
}

uint32_t ref_fp16_to_f32_bits_export(uint16_t h) {
    float v = ref_fp16_to_f32(h);
    uint32_t bits;
    memcpy(&bits, &v, sizeof(uint32_t));
    return bits;
}

typedef struct {
    double min_logit;
    double max_logit;
    uint32_t start_tok;
    uint32_t valid_kv_tokens;
    uint32_t naive_fp32_overflow_heads;
} DenseRefStats;

int dense_attention_reference(
    const float *q_f32,          /* [4 * 256] */
    const uint16_t *k_fp16,      /* [seq_len * 256] */
    const uint16_t *v_fp16,      /* [seq_len * 256] */
    uint32_t seq_len,
    uint32_t local_mode,         /* 1 -> W=512 sliding window, 0 -> global */
    double *out_fp64,            /* [4 * 256] */
    float *out_fp32_twopass,     /* [4 * 256] */
    DenseRefStats *stats_out
) {
    const uint32_t H_Q = 4u;
    const uint32_t D = 256u;
    const double SCALE64 = 0.0625;
    const float SCALE32 = 0.0625f;

    if (seq_len == 0u || q_f32 == NULL || k_fp16 == NULL || v_fp16 == NULL) {
        return -1;
    }

    uint32_t start_tok = 0u;
    if (local_mode != 0u && seq_len > 512u) {
        start_tok = seq_len - 512u;
    }
    uint32_t valid_len = seq_len - start_tok;

    double *logits64 = (double *)malloc((size_t)valid_len * sizeof(double));
    float  *logits32 = (float *)malloc((size_t)valid_len * sizeof(float));
    if (logits64 == NULL || logits32 == NULL) {
        free(logits64);
        free(logits32);
        return -2;
    }

    double global_min = DBL_MAX;
    double global_max = -DBL_MAX;
    uint32_t overflow_heads = 0u;

    for (uint32_t h = 0u; h < H_Q; ++h) {
        const float *qh = q_f32 + (size_t)h * D;
        double max64 = -INFINITY;
        float  max32 = -INFINITY;
        int head_naive_overflow = 0;

        /* Pass 1: Dense logits across all valid keys [start_tok .. seq_len - 1] */
        for (uint32_t idx = 0u; idx < valid_len; ++idx) {
            uint32_t t = start_tok + idx;
            const uint16_t *kt = k_fp16 + (size_t)t * D;
            double dot64 = 0.0;
            float  tree32[256];
            for (uint32_t d = 0u; d < D; ++d) {
                float kf = ref_fp16_to_f32(kt[d]);
                dot64 += (double)qh[d] * (double)kf;
                tree32[d] = qh[d] * kf;
            }
            for (uint32_t stride = 128u; stride > 0u; stride >>= 1u) {
                for (uint32_t i = 0u; i < stride; ++i) {
                    tree32[i] = tree32[2u * i] + tree32[2u * i + 1u];
                }
            }
            double s64 = dot64 * SCALE64;
            float  s32 = tree32[0] * SCALE32;
            logits64[idx] = s64;
            logits32[idx] = s32;

            if (s64 > max64) max64 = s64;
            if (s32 > max32) max32 = s32;
            if (s64 < global_min) global_min = s64;
            if (s64 > global_max) global_max = s64;
            if (!isfinite(expf(s32))) {
                head_naive_overflow = 1;
            }
        }
        if (head_naive_overflow) {
            overflow_heads += 1u;
        }

        /* Pass 2 (FP64 golden & dense two-pass FP32): global max-shifted softmax + V sum */
        double denom64 = 0.0;
        float  denom32 = 0.0f;
        double acc64[256];
        float  acc32[256];
        for (uint32_t d = 0u; d < D; ++d) {
            acc64[d] = 0.0;
            acc32[d] = 0.0f;
        }

        for (uint32_t idx = 0u; idx < valid_len; ++idx) {
            uint32_t t = start_tok + idx;
            const uint16_t *vt = v_fp16 + (size_t)t * D;
            double p64 = exp(logits64[idx] - max64);
            float  p32 = expf(logits32[idx] - max32);
            denom64 += p64;
            denom32 += p32;
            for (uint32_t d = 0u; d < D; ++d) {
                float vf = ref_fp16_to_f32(vt[d]);
                acc64[d] += p64 * (double)vf;
                acc32[d] += p32 * vf;
            }
        }

        for (uint32_t d = 0u; d < D; ++d) {
            out_fp64[h * D + d] = acc64[d] / denom64;
            out_fp32_twopass[h * D + d] = acc32[d] / denom32;
        }
    }

    if (stats_out != NULL) {
        stats_out->min_logit = global_min;
        stats_out->max_logit = global_max;
        stats_out->start_tok = start_tok;
        stats_out->valid_kv_tokens = valid_len;
        stats_out->naive_fp32_overflow_heads = overflow_heads;
    }

    free(logits64);
    free(logits32);
    return 0;
}
