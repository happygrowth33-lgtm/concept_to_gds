// Minimal bit-exact reproduction of the Layer-14 K-RoPE -> FP16 tie -> Q8_0 1-LSB divergence
// between KV260 Cortex-A53 (GCC 11.4.0, fused RoPE FMA) and macOS arm64 (AppleClang -ffp-contract=off).
#include <arm_neon.h>
#include <cmath>
#include <cstdint>
#include <cstring>
#include "attention_exact.h"
#include "expf_model.h"

static float exp_glibc_unfused(float f) { return expf_model(f, 0); }
static float exp_glibc_fused(float f) { return expf_model(f, 1); }
static float exp_host_libm(float f) { return ::expf(f); }

extern "C" int projection_check(const uint8_t* weights, const uint8_t* act, const uint8_t* gold, int k, int rows) {
    int mismatch = 0;
    for (int r = 0; r < rows; ++r) {
        float acc[2][4] = {};
        const auto* w = weights + r * (k / 32) * 34;
        for (int b = 0; b < k / 32; ++b) {
            const auto* wb = w + b * 34;
            const auto* xb = act + b * 34;
            float scale = gqa_h2f(
                static_cast<uint16_t>(wb[0] | (uint16_t(wb[1]) << 8))
            ) * gqa_h2f(
                static_cast<uint16_t>(xb[0] | (uint16_t(xb[1]) << 8))
            );
            const auto* wi = reinterpret_cast<const int8_t*>(wb + 2);
            const auto* xi = reinterpret_cast<const int8_t*>(xb + 2);
            for (int l = 0; l < 4; ++l) {
                int dot = 0;
                for (int j = 2 * l; j < 32; j += 8) {
                    dot += int(wi[j]) * xi[j] + int(wi[j + 1]) * xi[j + 1];
                }
                acc[b & 1][l] += float(dot) * scale;
            }
        }
        float a = (acc[0][0] + acc[0][1]) + (acc[0][2] + acc[0][3]);
        float b = (acc[1][0] + acc[1][1]) + (acc[1][2] + acc[1][3]);
        const float y = a + b;
        mismatch += std::memcmp(&y, gold + 4 * r, 4) != 0;
    }
    return mismatch;
}

static void rms_mul_256(const float* x, const float* w, float* out) {
    double sum = 0.0;
    for (int i = 0; i < 256; ++i) sum += static_cast<double>(x[i] * x[i]);
    const float mean = static_cast<float>(sum / 256.0);
    const float scale = 1.0f / std::sqrt(mean + 1e-6f);
    for (int i = 0; i < 256; ++i) out[i] = (x[i] * scale) * w[i];
}

// board_fma = 0: unfused (-ffp-contract=off): (x0 * c) - (x1 * s), (x0 * s) + (x1 * c)
// board_fma = 1: GCC AArch64 contraction:     fmaf(x0, c, -(x1 * s)), fmaf(x0, s, x1 * c)
static void rope_neox_256(const float* x, int pos, int board_fma, const float* board_trig, float* out) {
    const float theta_scale = std::pow(10000.0f, -2.0f / 256.0f);
    float theta = static_cast<float>(pos);
    float cache[256];
    for (int i0 = 0; i0 < 256; i0 += 2) {
        if (board_trig) {
            cache[i0 + 0] = board_trig[pos * 256 + i0 + 0];
            cache[i0 + 1] = board_trig[pos * 256 + i0 + 1];
        } else {
            cache[i0 + 0] = std::cos(theta);
            cache[i0 + 1] = std::sin(theta);
        }
        theta *= theta_scale;
    }
    for (int i0 = 0; i0 < 256; i0 += 2) {
        const int ic = i0 / 2;
        const float c = cache[i0 + 0];
        const float s = cache[i0 + 1];
        const float x0 = x[ic];
        const float x1 = x[ic + 128];
        if (!board_fma) {
            out[ic]       = (x0 * c) - (x1 * s);
            out[ic + 128] = (x0 * s) + (x1 * c);
        } else {
            out[ic]       = std::fma(x0, c, -(x1 * s));
            out[ic + 128] = std::fma(x0, s,   x1 * c);
        }
    }
}

static void quantize_q8_0_neon(const float* x, uint8_t* out, int k) {
    const int nb = k / 32;
    for (int i = 0; i < nb; ++i) {
        float32x4_t srcv[8], asrcv[8], amaxv[8];
        for (int j = 0; j < 8; ++j) srcv[j] = vld1q_f32(x + i * 32 + 4 * j);
        for (int j = 0; j < 8; ++j) asrcv[j] = vabsq_f32(srcv[j]);
        for (int j = 0; j < 4; ++j) amaxv[2 * j] = vmaxq_f32(asrcv[2 * j], asrcv[2 * j + 1]);
        for (int j = 0; j < 2; ++j) amaxv[4 * j] = vmaxq_f32(amaxv[4 * j], amaxv[4 * j + 2]);
        amaxv[0] = vmaxq_f32(amaxv[0], amaxv[4]);
        const float amax = vmaxvq_f32(amaxv[0]);
        const float d = amax / 127.0f;
        const float id = d ? 1.0f / d : 0.0f;
        const uint16_t dh = gqa_f2h(d);
        std::memcpy(out + i * 34, &dh, 2);
        auto* qs = reinterpret_cast<int8_t*>(out + i * 34 + 2);
        for (int j = 0; j < 8; ++j) {
            const float32x4_t v = vmulq_n_f32(srcv[j], id);
            const int32x4_t vi = vcvtnq_s32_f32(v);
            qs[4 * j + 0] = static_cast<int8_t>(vgetq_lane_s32(vi, 0));
            qs[4 * j + 1] = static_cast<int8_t>(vgetq_lane_s32(vi, 1));
            qs[4 * j + 2] = static_cast<int8_t>(vgetq_lane_s32(vi, 2));
            qs[4 * j + 3] = static_cast<int8_t>(vgetq_lane_s32(vi, 3));
        }
    }
}

struct Layer14Result {
    uint32_t k_f32_bits;
    uint16_t k_f16_bits;
    uint16_t pad0;
    uint32_t fattn_p2_d390_bits;
    uint32_t scaled_p2_d390_bits;
    int32_t  q_p2_d390;
    int32_t  k_f32_diffs_vs_mac_capture;
    int32_t  k_f16_diffs_vs_mac_capture;
    int32_t  act_byte_diffs_vs_a53;
    int32_t  act_byte_diffs_vs_mac;
};

extern "C" void eval_layer14_variant(
    const float* q_raw, const float* k_raw, const float* v_raw,
    const float* q_norm, const float* k_norm,
    const float* board_trig,
    const float* mac_k_f32_ref, const uint16_t* mac_k_f16_ref,
    const uint8_t* a53_act_ref, const uint8_t* mac_act_ref,
    int q_fma, int k_fma, int use_board_trig, int denom_fused, int exp_kind,
    Layer14Result* res
) {
    const float* trig = use_board_trig ? board_trig : nullptr;
    float q_scaled[6 * 1024];
    float k_roped[6 * 256];
    uint16_t k_f16[6 * 256];
    uint16_t v_f16[6 * 256];

    for (int p = 0; p < 6; ++p) {
        for (int h = 0; h < 4; ++h) {
            float tmp[256];
            rms_mul_256(q_raw + p * 1024 + h * 256, q_norm, tmp);
            rope_neox_256(tmp, p, q_fma, trig, q_scaled + p * 1024 + h * 256);
            for (int d = 0; d < 256; ++d) {
                q_scaled[p * 1024 + h * 256 + d] *= 0.0625f;
            }
        }
        float tmpk[256];
        rms_mul_256(k_raw + p * 256, k_norm, tmpk);
        rope_neox_256(tmpk, p, k_fma, trig, k_roped + p * 256);
        for (int d = 0; d < 256; ++d) {
            k_f16[p * 256 + d] = gqa_f2h(k_roped[p * 256 + d]);
            v_f16[p * 256 + d] = gqa_f2h(v_raw[p * 256 + d]);
        }
    }

    int kf32_diffs = 0;
    int kf16_diffs = 0;
    for (int i = 0; i < 6 * 256; ++i) {
        uint32_t u1, u2;
        std::memcpy(&u1, &k_roped[i], 4);
        std::memcpy(&u2, &mac_k_f32_ref[i], 4);
        if (u1 != u2) ++kf32_diffs;
        if (k_f16[i] != mac_k_f16_ref[i]) ++kf16_diffs;
    }

    gqa_fused_denominator = denom_fused;
    gqa_exp_fn fn = (exp_kind == 0) ? exp_host_libm
                  : (exp_kind == 1) ? exp_glibc_unfused
                                    : exp_glibc_fused;

    uint8_t act_out[6 * 1088];
    uint32_t fattn_bits = 0;
    uint32_t scaled_bits = 0;

    for (int p = 0; p < 6; ++p) {
        float fattn_out[1024];
        for (int h = 0; h < 4; ++h) {
            gqa_head(q_scaled + p * 1024 + h * 256, k_f16, v_f16, p + 1, 256, 1.0f, fn, fattn_out + h * 256);
        }
        quantize_q8_0_neon(fattn_out, act_out + p * 1088, 1024);
        if (p == 2) {
            float amax = 0.0f;
            for (int j = 0; j < 32; ++j) {
                amax = std::fmax(amax, std::fabs(fattn_out[12 * 32 + j]));
            }
            const float id = 1.0f / (amax / 127.0f);
            const float val = fattn_out[390];
            const float scaled = val * id;
            std::memcpy(&fattn_bits, &val, 4);
            std::memcpy(&scaled_bits, &scaled, 4);
        }
    }

    int diff_a53 = 0;
    int diff_mac = 0;
    for (int i = 0; i < 6 * 1088; ++i) {
        if (act_out[i] != a53_act_ref[i]) ++diff_a53;
        if (act_out[i] != mac_act_ref[i]) ++diff_mac;
    }

    uint32_t k_p2_d42_bits = 0;
    std::memcpy(&k_p2_d42_bits, &k_roped[2 * 256 + 42], 4);
    res->k_f32_bits = k_p2_d42_bits;
    res->k_f16_bits = k_f16[2 * 256 + 42];
    res->pad0 = 0;
    res->fattn_p2_d390_bits = fattn_bits;
    res->scaled_p2_d390_bits = scaled_bits;
    res->q_p2_d390 = static_cast<int8_t>(act_out[2 * 1088 + 12 * 34 + 2 + 6]);
    res->k_f32_diffs_vs_mac_capture = kf32_diffs;
    res->k_f16_diffs_vs_mac_capture = kf16_diffs;
    res->act_byte_diffs_vs_a53 = diff_a53;
    res->act_byte_diffs_vs_mac = diff_mac;
}
