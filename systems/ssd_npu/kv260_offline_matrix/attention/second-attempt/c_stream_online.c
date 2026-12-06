/* Blockwise Online-Stable Softmax & 4Q / 1-Shared-KV Tile Streaming Model.
 *
 * Compiled strictly with: clang -O2 -ffp-contract=off -fno-fast-math
 * Models hardware tile-by-tile KV fetch (each FP16 K tile and V tile fetched ONCE
 * and broadcast across all 4 query heads) with single-pass online max rescaling.
 */

#include <math.h>
#include <stdint.h>
#include <string.h>

static inline float stream_fp16_to_f32(uint16_t h) {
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

int streaming_attention_online_fp32(
    const float *q_f32,          /* [4 * 256] resident on-chip */
    const uint16_t *k_fp16_buf,  /* Linear [seq_len * 256] or ring [512 * 256] */
    const uint16_t *v_fp16_buf,  /* Linear [seq_len * 256] or ring [512 * 256] */
    uint32_t seq_len,
    uint32_t tile_tokens,        /* 32, 64, or 128 */
    uint32_t local_mode,         /* 1 -> W=512 sliding window, 0 -> global */
    uint32_t ring_en,            /* 1 -> 512-entry circular buffer at ring_head_tok */
    uint32_t ring_head_tok,      /* oldest valid slot in [0..511] when ring_en=1 */
    float *out_f32,              /* [4 * 256] */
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
    const float SCALE = 0.0625f;

    uint32_t start_tok = (local_mode != 0u && seq_len > 512u) ? (seq_len - 512u) : 0u;
    uint32_t valid_len = seq_len - start_tok;
    uint32_t num_tiles = (valid_len + tile_tokens - 1u) / tile_tokens;

    /* On-chip state per query head: m_h, l_h, o_acc_h[256] (4,128 B total) */
    float m_state[4];
    float l_state[4];
    float o_acc[4][256];
    for (uint32_t h = 0u; h < H_Q; ++h) {
        m_state[h] = -INFINITY;
        l_state[h] = 0.0f;
        for (uint32_t d = 0u; d < D; ++d) {
            o_acc[h][d] = 0.0f;
        }
    }

    /* On-chip shared KV tile SRAM buffer (up to 128 * 256 FP16 = 64 KiB each) */
    uint16_t k_tile_sram[128][256];
    uint16_t v_tile_sram[128][256];
    float    s_tile[4][128];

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

        /* 1. Single shared K-tile DMA read from DDR into on-chip tile SRAM */
        for (uint32_t k = 0u; k < t_valid; ++k) {
            uint32_t slot = ring_en ? ((ring_head_tok + tile_off + k) & 511u)
                                    : (start_tok + tile_off + k);
            memcpy(k_tile_sram[k], k_fp16_buf + (size_t)slot * D, D * sizeof(uint16_t));
        }
        k_bytes += (uint64_t)t_valid * D * sizeof(uint16_t);

        /* 2. Broadcast shared K tile across all 4 query heads (Q * K^T) */
        for (uint32_t k = 0u; k < t_valid; ++k) {
            float k_f32_row[256];
            for (uint32_t d = 0u; d < D; ++d) {
                k_f32_row[d] = stream_fp16_to_f32(k_tile_sram[k][d]);
            }
            for (uint32_t h = 0u; h < H_Q; ++h) {
                const float *qh = q_f32 + (size_t)h * D;
                float tree32[256];
                for (uint32_t d = 0u; d < D; ++d) {
                    tree32[d] = qh[d] * k_f32_row[d];
                }
                for (uint32_t stride = 128u; stride > 0u; stride >>= 1u) {
                    for (uint32_t i = 0u; i < stride; ++i) {
                        tree32[i] = tree32[2u * i] + tree32[2u * i + 1u];
                    }
                }
                s_tile[h][k] = tree32[0] * SCALE;
            }
        }

        /* 3. Single shared V-tile DMA read from DDR into on-chip tile SRAM */
        for (uint32_t k = 0u; k < t_valid; ++k) {
            uint32_t slot = ring_en ? ((ring_head_tok + tile_off + k) & 511u)
                                    : (start_tok + tile_off + k);
            memcpy(v_tile_sram[k], v_fp16_buf + (size_t)slot * D, D * sizeof(uint16_t));
        }
        v_bytes += (uint64_t)t_valid * D * sizeof(uint16_t);

        /* 4. Online stable softmax update + shared V broadcast across 4 Q heads */
        float v_f32_tile[128][256];
        for (uint32_t k = 0u; k < t_valid; ++k) {
            for (uint32_t d = 0u; d < D; ++d) {
                v_f32_tile[k][d] = stream_fp16_to_f32(v_tile_sram[k][d]);
            }
        }

        for (uint32_t h = 0u; h < H_Q; ++h) {
            float m_tile = -INFINITY;
            for (uint32_t k = 0u; k < t_valid; ++k) {
                if (s_tile[h][k] > m_tile) {
                    m_tile = s_tile[h][k];
                }
            }

            float m_prev = m_state[h];
            float m_new = (m_tile > m_prev) ? m_tile : m_prev;
            if (tile_idx > 0u && m_tile > m_prev) {
                rescale_events += 1u;
            }

            float alpha = (m_prev == -INFINITY) ? 0.0f : expf(m_prev - m_new);
            l_state[h] *= alpha;
            for (uint32_t d = 0u; d < D; ++d) {
                o_acc[h][d] *= alpha;
            }

            for (uint32_t k = 0u; k < t_valid; ++k) {
                float p_hk = expf(s_tile[h][k] - m_new);
                l_state[h] += p_hk;
                for (uint32_t d = 0u; d < D; ++d) {
                    o_acc[h][d] += p_hk * v_f32_tile[k][d];
                }
            }
            m_state[h] = m_new;
        }
    }

    /* 5. Final normalization once per query head */
    uint32_t bad_count = 0u;
    for (uint32_t h = 0u; h < H_Q; ++h) {
        float inv_l = 1.0f / l_state[h];
        for (uint32_t d = 0u; d < D; ++d) {
            float val = o_acc[h][d] * (1.0f / 1.0f);
            val = o_acc[h][d] / l_state[h];
            out_f32[h * D + d] = val;
            if (!isfinite(val)) {
                bad_count += 1u;
            }
            (void)inv_l;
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
