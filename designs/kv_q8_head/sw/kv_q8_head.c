#include "kv_q8_head.h"

#include <string.h>

/* float16 bits -> mantissa and exponent with value = m * 2^(e - 25). */
static int half_decode(uint16_t bits, uint32_t *mantissa, int *exponent) {
    const int e = (bits >> 10) & 31;
    *mantissa = e ? 1024u | (bits & 1023u) : (bits & 1023u);
    *exponent = e ? e : 1;
    return e == 31 ? -1 : 0;
}

int kv_q8_head_max_scale(const uint8_t *weights, uint32_t rows, uint16_t max_scale[KV_Q8_HEAD_BLOCKS]) {
    int status = 0;
    memset(max_scale, 0, KV_Q8_HEAD_BLOCKS * sizeof(max_scale[0]));
    for (uint32_t r = 0; r < rows; ++r) {
        for (int b = 0; b < KV_Q8_HEAD_BLOCKS; ++b) {
            const uint8_t *block = weights + (uint64_t)r * KV_Q8_HEAD_ROW_BYTES + 34 * b;
            /* Finite float16 magnitudes order like their bit patterns. */
            const uint16_t magnitude = (uint16_t)((block[0] | (block[1] << 8)) & 0x7fff);
            if ((magnitude >> 10) == 31) status = -1;
            if (magnitude > max_scale[b]) max_scale[b] = magnitude;
        }
    }
    return status;
}

int kv_q8_head_radius(const uint16_t max_scale[KV_Q8_HEAD_BLOCKS],
                      const uint8_t activation[KV_Q8_HEAD_ROW_BYTES], uint64_t *radius) {
    /* ceil(2^39 * sum_b max_scale_b * |activation scale_b|) + 20.
     * 2^39 = 2^-20 (float32 error coefficient) * 2^19 (largest sum of the
     * four absolute lane sums) * 2^40 (LSB). The 20 covers one floor per block. */
    unsigned __int128 total = 20;
    for (int b = 0; b < KV_Q8_HEAD_BLOCKS; ++b) {
        uint32_t wm, xm;
        int we, xe;
        const uint16_t xbits = (uint16_t)((activation[34 * b] | (activation[34 * b + 1] << 8)) & 0x7fff);
        if (half_decode(max_scale[b] & 0x7fff, &wm, &we) || half_decode(xbits, &xm, &xe)) return -1;
        const unsigned __int128 product = (unsigned __int128)wm * xm;
        const int shift = we + xe - 11;             /* 39 - 25 - 25 */
        if (shift >= 0) {
            total += product << shift;
        } else {
            const unsigned __int128 unit = (unsigned __int128)1 << -shift;
            total += (product + unit - 1) >> -shift;
        }
    }
    if (total >> 62) return -1;
    *radius = (uint64_t)total;
    return 0;
}

int kv_q8_head_certify(const kv_q8_head_result *tiles, const uint32_t *tile_rows, int tile_count,
                       uint64_t radius, uint32_t *token) {
    int found = 0;
    int64_t first = 0, second = 0;
    uint32_t first_index = 0;
    for (int t = 0; t < tile_count; ++t) {
        const kv_q8_head_result *tile = &tiles[t];
        const uint32_t rows = tile_rows[t];
        const uint32_t entries = rows < KV_Q8_HEAD_TOP ? rows : KV_Q8_HEAD_TOP;
        const uint64_t beats = KV_Q8_HEAD_ACTIVATION_BEATS + ((uint64_t)rows * KV_Q8_HEAD_ROW_BYTES + 15) / 16;
        if (tile->flags || tile->rows_done != rows || tile->beats_in != beats ||
            tile->top_valid != (1u << entries) - 1u)
            return 0;
        /* The two best rows overall are among each tile's two best. */
        for (uint32_t k = 0; k < entries && k < 2; ++k) {
            const int64_t value = tile->top_value[k];
            if (found == 0 || value > first) {
                if (found) second = first;
                first = value;
                first_index = tile->top_index[k];
            } else if (found == 1 || value > second) {
                second = value;
            }
            ++found;
        }
    }
    if (found == 0) return 0;
    if (found > 1) {
        const __int128 separation = (__int128)first - second;
        if (separation <= 2 * (__int128)radius) return 0;
    }
    *token = first_index;
    return 1;
}
