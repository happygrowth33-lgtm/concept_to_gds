/* Independent C99 Q8_0 Quantizer, Exact Q24.40 Fixed-Point Oracle, Hex Stream Writer,
 * and CSV Output Verifier (zero external Python dependencies, compiled with -ffp-contract=off).
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static inline float fp16_to_f32(uint16_t h) {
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

/* Round IEEE-754 float32 to IEEE-754 binary16 uint16 (round-to-nearest-even). */
static inline uint16_t f32_to_fp16_rne(float f) {
    uint32_t x;
    memcpy(&x, &f, sizeof(uint32_t));
    uint32_t sign = (x >> 16) & 0x8000u;
    int32_t  exp  = (int32_t)((x >> 23) & 0xFFu) - 127 + 15;
    uint32_t mant = x & 0x007FFFFFu;

    if (((x >> 23) & 0xFFu) == 0xFFu) {
        return (uint16_t)(sign | 0x7C00u | (mant ? 0x0200u : 0u));
    }
    if (exp <= 0) {
        if (exp < -10) return (uint16_t)sign;
        mant |= 0x00800000u;
        uint32_t shift = (uint32_t)(14 - exp);
        uint32_t half_bit = 1u << (shift - 1u);
        uint32_t q = mant >> shift;
        uint32_t rem = mant & ((1u << shift) - 1u);
        if (rem > half_bit || (rem == half_bit && (q & 1u))) q += 1u;
        return (uint16_t)(sign | q);
    }
    if (exp >= 31) {
        return (uint16_t)(sign | 0x7C00u);
    }
    uint32_t q = mant >> 13;
    uint32_t rem = mant & 0x1FFFu;
    if (rem > 0x1000u || (rem == 0x1000u && (q & 1u))) {
        q += 1u;
        if (q == 0x0400u) {
            q = 0u;
            exp += 1;
            if (exp >= 31) return (uint16_t)(sign | 0x7C00u);
        }
    }
    return (uint16_t)(sign | ((uint32_t)exp << 10) | q);
}

/* Quantize [num_tokens * 640] float32 activations into [num_tokens * 680] Q8_0 bytes,
 * matching projections/run.py quantize() bit-for-bit.
 */
void quantize_q8_0_640_batch(
    const float *x_f32,
    uint32_t num_tokens,
    uint8_t *out_q8_bytes
) {
    for (uint32_t t = 0u; t < num_tokens; ++t) {
        const float *xt = x_f32 + (size_t)t * 640u;
        uint8_t *dst = out_q8_bytes + (size_t)t * 680u;
        for (uint32_t b = 0u; b < 20u; ++b) {
            const float *blk = xt + b * 32u;
            float amax = 0.0f;
            for (uint32_t i = 0u; i < 32u; ++i) {
                float a = fabsf(blk[i]);
                if (a > amax) amax = a;
            }
            float sc = amax / 127.0f;
            float inv = (sc != 0.0f) ? (1.0f / sc) : 0.0f;
            uint16_t sc_h = f32_to_fp16_rne(sc);
            dst[b * 34u + 0u] = (uint8_t)(sc_h & 0xFFu);
            dst[b * 34u + 1u] = (uint8_t)((sc_h >> 8) & 0xFFu);
            for (uint32_t i = 0u; i < 32u; ++i) {
                float prod = blk[i] * inv;
                long r = lrintf(prod); /* IEEE round-to-nearest-even in default FE_TONEAREST */
                if (r < -128L) r = -128L;
                if (r >  127L) r =  127L;
                dst[b * 34u + 2u + i] = (uint8_t)((int8_t)r);
            }
        }
    }
}

static inline void decode_fp16_q40(uint16_t h, uint32_t *neg, uint32_t *e, uint32_t *man, uint32_t *spec) {
    uint32_t raw_e = (h >> 10) & 0x1Fu;
    *neg  = (h >> 15) & 1u;
    *spec = (raw_e == 31u) ? 1u : 0u;
    *e    = (raw_e == 0u) ? 1u : raw_e;
    *man  = ((raw_e != 0u) ? 0x0400u : 0u) | (h & 0x03FFu);
}

/* Exported helper so Python unit tests can cross-check exact __int128 Q40 against
 * IEEE-754 binary64 ldexp(dot * ws * xs, 40) on finite in-range Gemma blocks.
 */
int64_t q40_row_double_crosscheck(const uint8_t *w_row_680, const uint8_t *x_row_680) {
    int64_t acc = 0;
    for (uint32_t k = 0u; k < 20u; ++k) {
        const uint8_t *wk = w_row_680 + k * 34u;
        const uint8_t *xk = x_row_680 + k * 34u;
        uint16_t wh = (uint16_t)wk[0] | ((uint16_t)wk[1] << 8);
        uint16_t xh = (uint16_t)xk[0] | ((uint16_t)xk[1] << 8);
        double ws = (double)fp16_to_f32(wh);
        double xs = (double)fp16_to_f32(xh);
        int32_t dot = 0;
        for (uint32_t i = 0u; i < 32u; ++i) {
            dot += (int32_t)((int8_t)wk[2u + i]) * (int32_t)((int8_t)xk[2u + i]);
        }
        acc += (int64_t)floor(ldexp((double)dot * ws * xs, 40));
    }
    return acc;
}

/* Independent exact Q24.40 mathematical oracle using 128-bit exact integer math
 * (matching projections/run.py fixed_oracle() on all finite in-range inputs and
 * staying well-defined without C UB on directed overflow / exp=31 flag tests).
 */
void q40_fixed_oracle_batch(
    const uint8_t *w_q8,
    const uint8_t *x_q8,
    uint32_t rows,
    uint32_t batch_len,
    int64_t *out_q40,
    uint32_t *expected_flags_out
) {
    uint32_t flags = 0u;
    for (uint32_t r = 0u; r < rows; ++r) {
        const uint8_t *wr = w_q8 + (size_t)r * 680u;
        for (uint32_t b = 0u; b < batch_len; ++b) {
            const uint8_t *xb = x_q8 + (size_t)b * 680u;
            uint64_t acc_u64 = 0u;
            for (uint32_t k = 0u; k < 20u; ++k) {
                const uint8_t *wk = wr + k * 34u;
                const uint8_t *xk = xb + k * 34u;
                uint16_t wh = (uint16_t)wk[0] | ((uint16_t)wk[1] << 8);
                uint16_t xh = (uint16_t)xk[0] | ((uint16_t)xk[1] << 8);
                uint32_t wn, we, wm, wsp;
                uint32_t xn, xe, xm, xsp;
                decode_fp16_q40(wh, &wn, &we, &wm, &wsp);
                decode_fp16_q40(xh, &xn, &xe, &xm, &xsp);
                if (wsp | xsp) flags |= 2u;

                int32_t dot = 0;
                for (uint32_t i = 0u; i < 32u; ++i) {
                    dot += (int32_t)((int8_t)wk[2u + i]) * (int32_t)((int8_t)xk[2u + i]);
                }
                __int128 mag = (__int128)dot * (__int128)(wm * xm);
                if (wn ^ xn) mag = -mag;
                __int128 wide = mag << (we + xe);

                /* Check bits [127:73] sign-extension of bit 73 (exact term_overflow) */
                __int128 top_shifted = wide >> 73;
                if (top_shifted != 0 && top_shifted != -1) {
                    flags |= 1u;
                }
                uint64_t term_u64 = (uint64_t)(((unsigned __int128)wide) >> 10);
                uint64_t next_u64 = acc_u64 + term_u64;
                if ((((acc_u64 >> 63) & 1u) == ((term_u64 >> 63) & 1u)) &&
                    (((next_u64 >> 63) & 1u) != ((acc_u64 >> 63) & 1u))) {
                    flags |= 1u;
                }
                acc_u64 = next_u64;
            }
            out_q40[(size_t)r * batch_len + b] = (int64_t)acc_u64;
        }
    }
    if (expected_flags_out != NULL) {
        *expected_flags_out = flags;
    }
}

/* Parse prefill_ws_tb CSV ("row,tok,val,cyc\n") and verify every (row, tok) against
 * expected_q40[rows * batch_len], plus compare against optional float32 y_cpu[batch_len * rows].
 */
typedef struct {
    uint32_t total_lines;
    uint32_t q40_mismatches;
    uint32_t duplicate_or_oob;
    uint32_t cpu_tol_failures;
    uint32_t cpu_f32_bit_exact;
    double   max_abs_cpu_err;
    double   rms_cpu_err;
} CsvVerifyStats;

int verify_ws_csv(
    const char *csv_path,
    uint32_t row_base,
    uint32_t rows,
    uint32_t batch_len,
    const int64_t *expected_q40,
    const float *y_cpu_tok_major, /* optional [batch_len * rows] */
    CsvVerifyStats *stats_out
) {
    memset(stats_out, 0, sizeof(*stats_out));
    size_t total_cells = (size_t)rows * batch_len;
    uint8_t *seen = (uint8_t *)calloc(total_cells ? total_cells : 1u, 1u);
    if (!seen) return -1;

    FILE *fp = fopen(csv_path, "rb");
    if (!fp) {
        free(seen);
        return -2;
    }

    char buf[128];
    double sum_sq = 0.0;
    while (fgets(buf, sizeof(buf), fp) != NULL) {
        if (buf[0] == '\n' || buf[0] == '\0') continue;
        unsigned long long r_in = 0, t_in = 0, c_in = 0;
        long long v_in = 0;
        if (sscanf(buf, "%llu,%llu,%lld,%llu", &r_in, &t_in, &v_in, &c_in) != 4) {
            fclose(fp);
            free(seen);
            return -3;
        }
        stats_out->total_lines += 1u;
        if (r_in < row_base || (r_in - row_base) >= rows || t_in >= batch_len) {
            stats_out->duplicate_or_oob += 1u;
            continue;
        }
        uint32_t r = (uint32_t)(r_in - row_base);
        uint32_t t = (uint32_t)t_in;
        size_t idx = (size_t)r * batch_len + t;
        if (seen[idx]) {
            stats_out->duplicate_or_oob += 1u;
        }
        seen[idx] = 1u;

        if ((int64_t)v_in != expected_q40[idx]) {
            stats_out->q40_mismatches += 1u;
        }
        if (y_cpu_tok_major != NULL) {
            double y_rtl = ldexp((double)v_in, -40);
            float  y_ref = y_cpu_tok_major[(size_t)t * rows + r];
            double diff  = fabs(y_rtl - (double)y_ref);
            double tol   = 1.0e-5 + 1.0e-5 * fabs((double)y_ref);
            if (diff > stats_out->max_abs_cpu_err) stats_out->max_abs_cpu_err = diff;
            sum_sq += diff * diff;
            if (diff > tol) stats_out->cpu_tol_failures += 1u;
            float y_rtl_f32 = (float)y_rtl;
            uint32_t b_rtl, b_ref;
            memcpy(&b_rtl, &y_rtl_f32, 4);
            memcpy(&b_ref, &y_ref, 4);
            if (b_rtl == b_ref) stats_out->cpu_f32_bit_exact += 1u;
        }
    }
    fclose(fp);

    for (size_t i = 0u; i < total_cells; ++i) {
        if (!seen[i]) stats_out->duplicate_or_oob += 1u;
    }
    if (total_cells > 0u && y_cpu_tok_major != NULL) {
        stats_out->rms_cpu_err = sqrt(sum_sq / (double)total_cells);
    }
    free(seen);
    return 0;
}

int verify_scalar_ref_csv(
    const char *csv_path,
    uint32_t row_base,
    uint32_t rows,
    const int64_t *expected_col_q40, /* [rows] for this single token */
    uint32_t *mismatches_out
) {
    *mismatches_out = 0u;
    FILE *fp = fopen(csv_path, "rb");
    if (!fp) return -1;
    char buf[128];
    uint32_t count = 0u;
    while (fgets(buf, sizeof(buf), fp) != NULL) {
        if (buf[0] == '\n' || buf[0] == '\0') continue;
        unsigned long long r_in = 0, c_in = 0;
        long long v_in = 0;
        if (sscanf(buf, "%llu,%lld,%llu", &r_in, &v_in, &c_in) != 3) {
            fclose(fp);
            return -2;
        }
        if (r_in != (unsigned long long)(row_base + count) || count >= rows) {
            *mismatches_out += 1u;
        } else if ((int64_t)v_in != expected_col_q40[count]) {
            *mismatches_out += 1u;
        }
        count += 1u;
    }
    fclose(fp);
    if (count != rows) *mismatches_out += 1u;
    return 0;
}

/* Fast 128-bit little-endian hex writer for $readmemh (32 hex chars + '\n' per 16B beat). */
uint32_t write_beats_hex_file(
    const char *path,
    const uint8_t *payload,
    size_t payload_len
) {
    static const char HEX[16] = {
        '0','1','2','3','4','5','6','7','8','9','a','b','c','d','e','f'
    };
    FILE *fp = fopen(path, "wb");
    if (!fp) return 0u;

    size_t rem = payload_len % 16u;
    size_t pad = (rem == 0u) ? 0u : (16u - rem);
    size_t total = payload_len + pad;
    uint32_t beats = (uint32_t)(total / 16u);

    char line[33];
    line[32] = '\n';
    uint8_t beat_buf[16];

    for (uint32_t i = 0u; i < beats; ++i) {
        size_t off = (size_t)i * 16u;
        if (off + 16u <= payload_len) {
            memcpy(beat_buf, payload + off, 16u);
        } else {
            memset(beat_buf, 0, 16u);
            if (off < payload_len) {
                memcpy(beat_buf, payload + off, payload_len - off);
            }
        }
        for (int b = 0; b < 16; ++b) {
            uint8_t v = beat_buf[15 - b];
            line[2 * b + 0] = HEX[(v >> 4) & 0xFu];
            line[2 * b + 1] = HEX[v & 0xFu];
        }
        fwrite(line, 1u, 33u, fp);
    }
    fclose(fp);
    return beats;
}
