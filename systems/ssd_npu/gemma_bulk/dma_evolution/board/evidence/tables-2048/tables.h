// Library-dependent tables of the pinned llama.cpp CPU path, as plain C.
// The values depend on the C library's tanhf, powf, cosf and sinf, so they
// must be generated on the machine whose output is the reference.
#include <math.h>
#include <stdint.h>
#include <string.h>

static inline float tb_h2f(uint16_t h) {
    const uint32_t sign = (uint32_t)(h & 0x8000) << 16, e = (h >> 10) & 31, f = h & 1023;
    uint32_t u;
    if (e == 0) {
        if (f == 0) u = sign;
        else { int s = 0; uint32_t m = f; while (!(m & 1024)) { m <<= 1; s++; } u = sign | ((uint32_t)(113 - s) << 23) | ((m & 1023) << 13); }
    } else if (e == 31) u = sign | 0x7f800000u | (f << 13);
    else u = sign | ((e + 112) << 23) | (f << 13);
    float out; memcpy(&out, &u, 4); return out;
}
static inline uint16_t tb_f2h(float x) {                 // round to nearest even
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
    m |= 0x800000; const int shift = -e - 1;
    const uint32_t mask = (1u << shift) - 1, rest = m & mask, halfway = 1u << (shift - 1);
    uint32_t r = m >> shift; if (rest > halfway || (rest == halfway && (r & 1))) r++;
    return (uint16_t)(sign | r);
}

// GELU table entry for FP16 bit pattern i, in the operation order of ggml_gelu_f32.
static inline uint16_t tb_gelu_entry(uint32_t i) {
    const float x = tb_h2f((uint16_t)i);
    const float xx = x * x, a = 0.044715f * xx, b = 1.0f + a;
    const float c = 0.79788456080286535587989211986876f * x, d = c * b;
    const float t = tanhf(d), e = 1.0f + t, h = 0.5f * x;
    return tb_f2h(h * e);
}

// RoPE cache row for one position: n_dims/2 pairs (cos, sin), extrapolation off.
static inline void tb_rope_row(int32_t position, int n_dims, float freq_base, float freq_scale, float attn_factor, float* row) {
    const float theta_scale = powf(freq_base, -2.0f / n_dims);
    float theta = (float)(int64_t)position;
    for (int i0 = 0; i0 < n_dims; i0 += 2) {
        const float angle = freq_scale * theta;
        row[i0] = cosf(angle) * attn_factor;
        row[i0 + 1] = sinf(angle) * attn_factor;
        theta *= theta_scale;
    }
}
