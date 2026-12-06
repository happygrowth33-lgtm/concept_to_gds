#ifndef KHH2_MERGE_H
#define KHH2_MERGE_H
#include "khh2_user.h"
#include <stdbool.h>

enum khh2_status { KHH2_INVALID = -1, KHH2_FALLBACK = 0, KHH2_RANKED = 1 };

static bool khh2_precedes(const struct khh2_reply *r, unsigned a, unsigned b) {
    return r->score_q40[a] > r->score_q40[b] ||
           (r->score_q40[a] == r->score_q40[b] && r->id[a] < r->id[b]);
}

/* The indices returned below reference the actual wire reply. */
static enum khh2_status khh2_global_top2(const struct khh2_reply *r,
                                          unsigned *first, unsigned *second) {
    enum { N = KHH2_REPLY_PORTS * KHH2_REPLY_RANKS };
    unsigned a = N, b = N;
    bool fallback = false;
    for (unsigned p = 0; p < KHH2_REPLY_PORTS; p++) {
        unsigned base = p * KHH2_REPLY_RANKS;
        if (r->rows_done[p] != KHH2_REPLY_PER_PORT || r->beats_in[p] != KHH2_REPLY_BEATS ||
            (r->flags[p] & ~3U)) return KHH2_INVALID;
        if (r->flags[p]) {
            fallback = true;
            continue;
        }
        if (r->top_valid[p] != 15) return KHH2_INVALID;
        for (unsigned rank = 0; rank < KHH2_REPLY_RANKS; rank++) {
            unsigned i = base + rank;
            if (r->id[i] / KHH2_REPLY_PER_PORT != p) return KHH2_INVALID;
            for (unsigned j = base; j < i; j++)
                if (r->id[j] == r->id[i]) return KHH2_INVALID;
            if (rank && !khh2_precedes(r, i - 1, i)) return KHH2_INVALID;
            if (a == N || khh2_precedes(r, i, a)) {
                b = a;
                a = i;
            } else if (b == N || khh2_precedes(r, i, b)) {
                b = i;
            }
        }
    }
    if (fallback) return KHH2_FALLBACK;
    *first = a;
    *second = b;
    return KHH2_RANKED;
}
#endif
