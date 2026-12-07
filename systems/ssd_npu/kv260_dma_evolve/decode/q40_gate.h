#ifndef KV260_Q40_HEAD_GATE_H
#define KV260_Q40_HEAD_GATE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif
bool q40_head_radius(const uint16_t weight_absmax[20], const uint16_t activation[20],
                     uint64_t *radius);
bool q40_head_winner(bool inputs_ok, uint32_t rows_seen,
                     const uint16_t weight_absmax[20], const uint16_t activation[20],
                     uint32_t first_id, int64_t first, uint32_t second_id, int64_t second,
                     uint32_t *token);
#ifdef __cplusplus
}
#endif
#endif
