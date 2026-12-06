/* Host side of kv_q8_head_tile: result layout, certificate radius and the
 * greedy certificate. Values are signed fixed point with LSB 2^-40. */
#ifndef KV_Q8_HEAD_H
#define KV_Q8_HEAD_H

#include <stdint.h>

#define KV_Q8_HEAD_BLOCKS 20
#define KV_Q8_HEAD_ROW_BYTES 680
#define KV_Q8_HEAD_ACTIVATION_BEATS 43
#define KV_Q8_HEAD_TOP 4
#define KV_Q8_HEAD_FLAG_OVERFLOW 1u
#define KV_Q8_HEAD_FLAG_SPECIAL 2u

/* One tile's outputs after `done`. Entry 0 is the best row. */
typedef struct {
    uint32_t top_valid;                     /* bit k set when entry k is valid */
    uint32_t flags;
    uint32_t rows_done;
    uint32_t beats_in;
    uint64_t checksum;                      /* wrapping sum of every row value */
    uint32_t top_index[KV_Q8_HEAD_TOP];
    int64_t  top_value[KV_Q8_HEAD_TOP];
} kv_q8_head_result;

/* Largest float16 scale magnitude per block position over `rows` weight rows
 * (GGUF Q8_0 layout). Run once per weight buffer. Returns 0, or -1 when a
 * scale is Inf or NaN. */
int kv_q8_head_max_scale(const uint8_t *weights, uint32_t rows, uint16_t max_scale[KV_Q8_HEAD_BLOCKS]);

/* Per-token radius in LSB units. Every row's tile value is within `radius`
 * of the board's float32 logit times 2^40. Returns 0, or -1 when a scale is
 * Inf or NaN or the radius does not fit. */
int kv_q8_head_radius(const uint16_t max_scale[KV_Q8_HEAD_BLOCKS],
                      const uint8_t activation[KV_Q8_HEAD_ROW_BYTES], uint64_t *radius);

/* Returns 1 and sets *token when the best row over all tiles is the board's
 * greedy token. Returns 0 when the caller must run the original CPU head:
 * a flag is set, a counter disagrees with tile_rows, or the two best values
 * are within 2 * radius. The tiles must cover every vocabulary row once. */
int kv_q8_head_certify(const kv_q8_head_result *tiles, const uint32_t *tile_rows, int tile_count,
                       uint64_t radius, uint32_t *token);

#endif
