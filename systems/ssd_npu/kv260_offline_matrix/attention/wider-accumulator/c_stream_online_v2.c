/* V2 (Wider Internal Accumulation): Blockwise Online-Stable 4Q / 1-Shared-KV Model.
 *
 * Compiled strictly with: clang -O2 -ffp-contract=off -fno-fast-math
 *
 * Precision contract (explicitly labeled):
 *   - Inputs:  Q in IEEE-754 binary32 (FP32), K and V in IEEE-754 binary16 (FP16).
 *   - Q*K dot: Exact 35-bit (24b x 11b) products accumulated in IEEE-754 binary64
 *              (53-bit significand, 18 guard bits above exact product).
 *   - Softmax: Per-head running max m_h, denominator l_h, rescale alpha_h = exp(m_prev - m_new),
 *              and tile weights p_hk = exp(s_hk - m_new) in IEEE-754 binary64.
 *   - P*V acc: Per-head weighted value state o_acc[4][256] accumulated and rescaled in
 *              IEEE-754 binary64 (8,192 B state SRAM across 4 heads), then normalized
 *              once after the final tile and rounded once (RNE) to IEEE-754 binary32 out_f32.
 *
 * Exports both:
 *   1. streaming_attention_online_fp32(...) — ABI-compatible with V1 and external
 *      smoke checks (outputs binary32 out_f32).
 *   2. streaming_attention_online_v2_dual(...) — outputs BOTH binary32 out_f32 and
 *      pre-cast binary64 out_f64 to isolate irreducible final binary32 ULP rounding.
 */

#include <math.h>
#include <stdint.h>
#include <string.h>

static inline float v2_fp16_to_f32(uint16_t h) {
    uint32_t sign = ((uint32_t)(h & 0x8000u)) << 16;
    uint32_t exp  = (h >> 10) & 0x1Fu;
    uint32_t mant = h & 0x03FFu;
    uint32_t bits;

    if (exp == 0u) {
        if (mant == 0u) {
            bits = sign;
        } else {
            uint32_t e32 = 113u;
            while ((mant & 0x0400u) == 0u) {
                mant <<= 1;
                e32 -= 1u;
            }
            bits = sign | (e32 << 23) | ((mant & 0x03FFu) << 13);
        }
    } else if (exp == 31u) {
        bits = sign | (mant == 0u ? 0x7F800000u : (0x7FC00000u | (mant << 13)));
    } else {
        bits = sign | ((exp + 112u) << 23) | (mant << 13);
    }

    float out;
    memcpy(&out, &bits, sizeof(float));
    return out;
}

typedef struct {
    uint32_t valid_kv_tokens;
    uint32_t tiles_issued;
    uint32_t tail_tokens;
    uint64_t k_bytes_read;
    uint64_t v_bytes_read;
    uint32_t rescale_events;
    uint32_t nan_inf_count;
} StreamOnlineStats;

int streaming_attention_online_v2_dual(
    const float *q_f32,          /* [4 * 256] resident on-chip (FP32) */
    const uint16_t *k_fp16_buf,  /* Linear [seq_len * 256] or ring [512 * 256] (FP16) */
    const uint16_t *v_fp16_buf,  /* Linear [seq_len * 256] or ring [512 * 256] (FP16) */
    uint32_t seq_len,
    uint32_t tile_tokens,        /* 32, 64, or 128 */
    uint32_t local_mode,         /* 1 -> W=512 sliding window, 0 -> global */
    uint32_t ring_en,            /* 1 -> 512-entry circular buffer at ring_head_tok */
    uint32_t ring_head_tok,      /* oldest valid slot in [0..511] when ring_en=1 */
    float *out_f32,              /* [4 * 256] single-RNE binary32 output */
    double *out_f64_opt,         /* optional [4 * 256] pre-rounding binary64 output */
    StreamOnlineStats *stats_out
) {
    if (seq_len == 0u || (tile_tokens != 32u && tile_tokens != 64u && tile_tokens != 128u)) {
        return -1;
    }
    if (ring_en != 0u && local_mode == 0u) {
        return -2;
    }

    const uint32_t H_Q = 4u;
    const uint32_t D = 256u;
    const double SCALE64 = 0.0625; /* exact 2^-4 */

    uint32_t start_tok = (local_mode != 0u && seq_len > 512u) ? (seq_len - 512u) : 0u;
    uint32_t valid_len = seq_len - start_tok;
    uint32_t num_tiles = (valid_len + tile_tokens - 1u) / tile_tokens;

    /* Wider binary64 on-chip online state per query head:
     *   m_state[4] (32 B) + l_state[4] (32 B) + o_acc[4][256] (8,192 B) = 8,256 B total
     *   (2x state SRAM vs V1's 4,128 B).
     */
    double m_state[4];
    double l_state[4];
    double o_acc[4][256];
    for (uint32_t h = 0u; h < H_Q; ++h) {
        m_state[h] = -INFINITY;
        l_state[h] = 0.0;
        for (uint32_t d = 0u; d < D; ++d) {
            o_acc[h][d] = 0.0;
        }
    }

    /* Shared FP16 KV tile SRAM buffer (identical DDR traffic & tile BRAM to V1!) */
    uint16_t k_tile_sram[128][256];
    uint16_t v_tile_sram[128][256];
    double   s_tile[4][128];

    uint64_t k_bytes = 0u;
    uint64_t v_bytes = 0u;
    uint32_t rescale_events = 0u;
    uint32_t last_t_valid = 0u;

    for (uint32_t tile_idx = 0u; tile_idx < num_tiles; ++tile_idx) {
        uint32_t tile_off = tile_idx * tile_tokens;
        uint32_t t_valid = valid_len - tile_off;
        if (t_valid > tile_tokens) {
            t_valid = tile_tokens;
        }
        last_t_valid = t_valid;

        /* 1. Single shared K-tile DMA read from DDR (FP16) */
        for (uint32_t k = 0u; k < t_valid; ++k) {
            uint32_t slot = ring_en ? ((ring_head_tok + tile_off + k) & 511u)
                                    : (start_tok + tile_off + k);
            memcpy(k_tile_sram[k], k_fp16_buf + (size_t)slot * D, D * sizeof(uint16_t));
        }
        k_bytes += (uint64_t)t_valid * D * sizeof(uint16_t);

        /* 2. Broadcast shared K tile across 4 Q heads with wider binary64 dot accumulation */
        for (uint32_t k = 0u; k < t_valid; ++k) {
            double k_f64_row[256];
            for (uint32_t d = 0u; d < D; ++d) {
                k_f64_row[d] = (double)v2_fp16_to_f32(k_tile_sram[k][d]);
            }
            for (uint32_t h = 0u; h < H_Q; ++h) {
                const float *qh = q_f32 + (size_t)h * D;
                double dot64 = 0.0;
                for (uint32_t d = 0u; d < D; ++d) {
                    /* Exact 35b product (24b FP32 * 11b FP16) accumulated in 53b binary64 */
                    dot64 += (double)qh[d] * k_f64_row[d];
                }
                s_tile[h][k] = dot64 * SCALE64;
            }
        }

        /* 3. Single shared V-tile DMA read from DDR (FP16) */
        for (uint32_t k = 0u; k < t_valid; ++k) {
            uint32_t slot = ring_en ? ((ring_head_tok + tile_off + k) & 511u)
                                    : (start_tok + tile_off + k);
            memcpy(v_tile_sram[k], v_fp16_buf + (size_t)slot * D, D * sizeof(uint16_t));
        }
        v_bytes += (uint64_t)t_valid * D * sizeof(uint16_t);

        /* 4. Wider binary64 online softmax + shared V broadcast across 4 Q heads */
        double v_f64_tile[128][256];
        for (uint32_t k = 0u; k < t_valid; ++k) {
            for (uint32_t d = 0u; d < D; ++d) {
                v_f64_tile[k][d] = (double)v2_fp16_to_f32(v_tile_sram[k][d]);
            }
        }

        for (uint32_t h = 0u; h < H_Q; ++h) {
            double m_tile = -INFINITY;
            for (uint32_t k = 0u; k < t_valid; ++k) {
                if (s_tile[h][k] > m_tile) {
                    m_tile = s_tile[h][k];
                }
            }

            double m_prev = m_state[h];
            double m_new = (m_tile > m_prev) ? m_tile : m_prev;
            if (tile_idx > 0u && m_tile > m_prev) {
                rescale_events += 1u;
            }

            double alpha = (m_prev == -INFINITY) ? 0.0 : exp(m_prev - m_new);
            l_state[h] *= alpha;
            for (uint32_t d = 0u; d < D; ++d) {
                o_acc[h][d] *= alpha;
            }

            for (uint32_t k = 0u; k < t_valid; ++k) {
                double p_hk = exp(s_tile[h][k] - m_new);
                l_state[h] += p_hk;
                for (uint32_t d = 0u; d < D; ++d) {
                    o_acc[h][d] += p_hk * v_f64_tile[k][d];
                }
            }
            m_state[h] = m_new;
        }
    }

    /* 5. Epilogue: normalize once in binary64, then single round-to-nearest-even to binary32 */
    uint32_t bad_count = 0u;
    for (uint32_t h = 0u; h < H_Q; ++h) {
        for (uint32_t d = 0u; d < D; ++d) {
            double val64 = o_acc[h][d] / l_state[h];
            float  val32 = (float)val64;
            if (out_f64_opt != NULL) {
                out_f64_opt[h * D + d] = val64;
            }
            out_f32[h * D + d] = val32;
            if (!isfinite(val32)) {
                bad_count += 1u;
            }
        }
    }

    if (stats_out != NULL) {
        stats_out->valid_kv_tokens = valid_len;
        stats_out->tiles_issued = num_tiles;
        stats_out->tail_tokens = last_t_valid;
        stats_out->k_bytes_read = k_bytes;
        stats_out->v_bytes_read = v_bytes;
        stats_out->rescale_events = rescale_events;
        stats_out->nan_inf_count = bad_count;
    }
    return 0;
}

int streaming_attention_online_fp32(
    const float *q_f32,
    const uint16_t *k_fp16_buf,
    const uint16_t *v_fp16_buf,
    uint32_t seq_len,
    uint32_t tile_tokens,
    uint32_t local_mode,
    uint32_t ring_en,
    uint32_t ring_head_tok,
    float *out_f32,
    StreamOnlineStats *stats_out
) {
    return streaming_attention_online_v2_dual(
        q_f32,
        k_fp16_buf,
        v_fp16_buf,
        seq_len,
        tile_tokens,
        local_mode,
        ring_en,
        ring_head_tok,
        out_f32,
        NULL,
        stats_out
    );
}
