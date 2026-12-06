/* CPU-side Q40 greedy gate for the hash-pinned Q8_0 Gemma 270M head.
 * Caller owns DMA completion, exact disjoint row coverage, global top-2 merge,
 * buffer model/hash, every tile's fault flags, activation epoch, sampler mode,
 * and fallback to unmodified CPU logits. Any failed check must clear inputs_ok.
 */

#include "q40_gate.h"

static unsigned magnitude(uint16_t h) {
    return (h & 1023u) | ((h & 0x7c00u) ? 1024u : 0u);
}

static unsigned exponent(uint16_t h) {
    unsigned e = (h >> 10) & 31u;
    return e ? e : 1u;
}

bool q40_head_radius(const uint16_t weight_absmax[20], const uint16_t activation[20],
                     uint64_t *radius) {
    uint64_t sum = 0;
    for (unsigned b = 0; b < 20; ++b) {
        unsigned a = exponent(weight_absmax[b]), x = exponent(activation[b]);
        if (a == 31 || x == 31) return false;
        uint64_t m = (uint64_t)magnitude(weight_absmax[b]) * magnitude(activation[b]);
        if (!m) continue;
        unsigned shift = a + x - 2;
        const uint64_t limit = UINT64_C(1) << 42;
        if (shift > 42 || m > (limit >> shift)) return false;
        sum += m << shift;
    }
    *radius = (sum + 511) / 512 + 20;
    return true;
}

bool q40_head_winner(bool inputs_ok, uint32_t rows_seen,
                     const uint16_t weight_absmax[20], const uint16_t activation[20],
                     uint32_t first_id, int64_t first, uint32_t second_id, int64_t second,
                     uint32_t *token) {
    uint64_t radius;
    if (!inputs_ok || rows_seen != 262144 || first_id >= 262144 || second_id >= 262144 ||
        first_id == second_id || first <= second ||
        !q40_head_radius(weight_absmax, activation, &radius)) return false;
    /* Unsigned subtraction gives the mathematical difference for ordered int64s. */
    if ((uint64_t)first - (uint64_t)second <= 2*radius) return false;
    *token = first_id;
    return true;
}
