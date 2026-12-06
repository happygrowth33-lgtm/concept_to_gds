/* Single context, four-thread CPU. Only worker zero writes these counters. */
enum { Q, K, V, O, GATE, UP, DOWN, HEAD, EXTRA_MATMUL, OTHER, GROUPS };
static const char *profile_names[] = {"q","k","v","o","gate","up","down","head","extra_matmul","other"};
struct profile_bucket {
    uint64_t ns, calls, bytes;
    int64_t k, n;
};
static struct profile_bucket buckets[2][GROUPS];
static unsigned graphs[2];

static uint64_t profile_now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC_RAW, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}

static int profile_group(const struct ggml_tensor *node) {
    if (node->op != GGML_OP_MUL_MAT) return OTHER;
    const char *weight = node->src[0]->name;
    if (strstr(weight, ".attn_q.weight")) return Q;
    if (strstr(weight, ".attn_k.weight")) return K;
    if (strstr(weight, ".attn_v.weight")) return V;
    if (strstr(weight, ".attn_output.weight")) return O;
    if (strstr(weight, ".ffn_gate.weight")) return GATE;
    if (strstr(weight, ".ffn_up.weight")) return UP;
    if (strstr(weight, ".ffn_down.weight")) return DOWN;
    if (strstr(weight, "token_embd.weight") || strstr(weight,"output.weight")) return HEAD;
    return EXTRA_MATMUL;
}

static void profile_graph(const struct ggml_cgraph *g, const uint64_t *timestamps, int phase) {
    graphs[phase]++;
    for (int i = 0; i < g->n_nodes; ++i) {
        const struct ggml_tensor *node = g->nodes[i];
        int group = profile_group(node);
        struct profile_bucket *b = &buckets[phase][group];
        b->calls++;
        b->ns += timestamps[i+1] - timestamps[i];
        if (group != OTHER) {
            const struct ggml_tensor *w = node->src[0];
            b->bytes += ggml_nbytes(w);
            b->k = w->ne[0]; b->n = w->ne[1];
        }
    }
}

__attribute__((destructor)) static void profile_print(void) {
    for (int p = 0; p < 2; ++p) {
        if (!graphs[p]) continue;
        for (int i = 0; i < GROUPS; ++i) {
            struct profile_bucket *b = &buckets[p][i];
            fprintf(stderr, "GEMMA_PROFILE %s %s %llu %llu %llu %lld %lld %u\n",
                    p ? "decode":"prefill", profile_names[i],
                    (unsigned long long)b->ns, (unsigned long long)b->calls,
                    (unsigned long long)b->bytes, (long long)b->k, (long long)b->n, graphs[p]);
        }
    }
}
