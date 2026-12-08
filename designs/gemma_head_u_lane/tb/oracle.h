// Software oracle for the first-pass bound, written independently of the RTL
// structure: integer lane-sum INTERVALS from the high nibbles, then the A53
// kernel order in float32 taking the larger product at each lane. Build with
// -ffp-contract=off.
#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>

static inline float half_to_float(uint16_t h) {
    const uint32_t sign = (uint32_t)(h & 0x8000) << 16, e = (h >> 10) & 31, f = h & 1023;
    uint32_t u;
    if (e == 0) {
        if (f == 0) u = sign;
        else { int s = 0; uint32_t m = f; while (!(m & 1024)) { m <<= 1; s++; } u = sign | ((uint32_t)(113 - s) << 23) | ((m & 1023) << 13); }
    } else if (e == 31) u = sign | 0x7f800000u | (f << 13);
    else u = sign | ((e + 112) << 23) | (f << 13);
    float out; memcpy(&out, &u, 4); return out;
}
static inline uint32_t bits_of(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }
static inline uint32_t canonical(uint32_t u) { return (u & 0x7fffffffu) ? u : 0; }          // signed zero aside
static inline int lane_of(int i) { return (i % 8) / 2; }

// Exact score F of one 680-byte row against a 680-byte quantized activation.
static inline float oracle_f(const uint8_t* row, const uint8_t* act) {
    float acc[2][4] = {{0, 0, 0, 0}, {0, 0, 0, 0}};
    for (int b = 0; b < 20; ++b) {
        uint16_t ws, xs; memcpy(&ws, row + 34 * b, 2); memcpy(&xs, act + 34 * b, 2);
        int32_t lane[4] = {0, 0, 0, 0};
        for (int i = 0; i < 32; ++i) lane[lane_of(i)] += (int32_t)(int8_t)row[34 * b + 2 + i] * (int8_t)act[34 * b + 2 + i];
        const float scale = half_to_float(ws) * half_to_float(xs);
        for (int l = 0; l < 4; ++l) { const float term = (float)lane[l] * scale; acc[b & 1][l] = acc[b & 1][l] + term; }
    }
    return ((acc[0][0] + acc[0][1]) + (acc[0][2] + acc[0][3])) + ((acc[1][0] + acc[1][1]) + (acc[1][2] + acc[1][3]));
}
// Upper bound U of one 360-byte high-plane row. nibble(i) is in -8..7.
static inline float oracle_u(const uint8_t* hrow, const uint8_t* act) {
    float acc[2][4] = {{0, 0, 0, 0}, {0, 0, 0, 0}};
    for (int b = 0; b < 20; ++b) {
        uint16_t ws, xs; memcpy(&ws, hrow + 18 * b, 2); memcpy(&xs, act + 34 * b, 2);
        int32_t high[4] = {0, 0, 0, 0}, pos[4] = {0, 0, 0, 0}, neg[4] = {0, 0, 0, 0};
        for (int i = 0; i < 32; ++i) {
            const int byte = hrow[18 * b + 2 + i / 2], n = (i & 1) ? byte >> 4 : byte & 15, h = n >= 8 ? n - 16 : n;
            const int x = (int8_t)act[34 * b + 2 + i];
            high[lane_of(i)] += 16 * h * x;
            if (x > 0) pos[lane_of(i)] += 15 * x; else neg[lane_of(i)] += 15 * x;
        }
        const float scale = half_to_float(ws) * half_to_float(xs);
        for (int l = 0; l < 4; ++l) {
            const float lo = (float)(high[l] + neg[l]) * scale, hi = (float)(high[l] + pos[l]) * scale;
            acc[b & 1][l] = acc[b & 1][l] + (lo > hi ? lo : hi);
        }
    }
    return ((acc[0][0] + acc[0][1]) + (acc[0][2] + acc[0][3])) + ((acc[1][0] + acc[1][1]) + (acc[1][2] + acc[1][3]));
}
// 680-byte original row to 360-byte high-plane row (spec packing).
static inline void to_high_plane(const uint8_t* row, uint8_t* hrow) {
    for (int b = 0; b < 20; ++b) {
        hrow[18 * b] = row[34 * b]; hrow[18 * b + 1] = row[34 * b + 1];
        for (int j = 0; j < 16; ++j) {
            const int a = ((int8_t)row[34 * b + 2 + 2 * j]) >> 4, c = ((int8_t)row[34 * b + 3 + 2 * j]) >> 4;
            hrow[18 * b + 2 + j] = (uint8_t)((a & 15) | ((c & 15) << 4));
        }
    }
}
// ggml's Q8_0 activation quantizer: 640 floats to 20 blocks of 34 bytes.
static inline uint16_t float_to_half(float x) {
    uint32_t u = bits_of(x); const uint32_t sign = (u >> 16) & 0x8000; const int32_t e = (int32_t)((u >> 23) & 255) - 127; uint32_t m = u & 0x7fffff;
    if (((u >> 23) & 255) == 255) return (uint16_t)(sign | 0x7c00 | (m ? 0x200 | (m >> 13) : 0));
    if (e > 15) return (uint16_t)(sign | 0x7c00);
    if (e >= -14) { uint32_t h = ((uint32_t)(e + 15) << 10) | (m >> 13); const uint32_t rest = m & 0x1fff; if (rest > 0x1000 || (rest == 0x1000 && (h & 1))) h++; return (uint16_t)(sign | h); }
    if (e < -25) return (uint16_t)sign;
    m |= 0x800000; const int shift = -e - 1; const uint32_t mask = (1u << shift) - 1, rest = m & mask, halfway = 1u << (shift - 1);
    uint32_t r = m >> shift; if (rest > halfway || (rest == halfway && (r & 1))) r++;
    return (uint16_t)(sign | r);
}
static inline void quantize_activation(const float* x, uint8_t* act) {
    for (int b = 0; b < 20; ++b) {
        float amax = 0;
        for (int i = 0; i < 32; ++i) amax = std::fmax(amax, std::fabs(x[32 * b + i]));
        const float d = amax / 127.0f, id = d ? 1.0f / d : 0.0f;
        const uint16_t h = float_to_half(d); memcpy(act + 34 * b, &h, 2);
        for (int i = 0; i < 32; ++i) act[34 * b + 2 + i] = (uint8_t)(int8_t)std::nearbyintf(x[32 * b + i] * id);
    }
}
