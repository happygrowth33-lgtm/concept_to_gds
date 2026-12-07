// Writes attention fixtures from the pinned runtime and checks attention_exact.h
// against every flash attention node. See README.md for the record layout.
#include "llama.h"
#include "ggml.h"
#include "attention_exact.h"
#include "../expf/expf_model.h"
#include <cstdio>
#include <cstdlib>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

static std::map<const ggml_tensor*, std::vector<float>> snapshot;
static int graph_index;
static std::set<int> dump_steps;
static FILE* fixture;
static long nodes, values, host_mismatch, glibc_differs, records, conversion_mismatch;
static float glibc_exp(float x) { return expf_model(x, 0); }
static float host_exp(float x) { return expf(x); }

static bool callback(ggml_tensor* t, bool ask, void*) {
    if (ask) return true;
    if (t->op != GGML_OP_FLASH_ATTN_EXT) {
        if (t->type == GGML_TYPE_F32 && ggml_is_contiguous(t)) {
            const float* d = (const float*)t->data; snapshot[t].assign(d, d + ggml_nelements(t));
        }
        return true;
    }
    const ggml_tensor *q = t->src[0], *k = t->src[1], *v = t->src[2], *mask = t->src[3];
    float scale; memcpy(&scale, t->op_params, 4);
    const int D = (int)k->ne[0], N = (int)q->ne[1], heads = (int)q->ne[2], nkv = (int)k->ne[1];
    const ggml_tensor* base = q; while (base->view_src) base = base->view_src;
    if (!snapshot.count(base) || !mask) throw std::runtime_error("unexpected attention node");
    const float* qbase = snapshot[base].data();
    const int layer = atoi(strrchr(t->name, '-') + 1);
    for (int iq1 = 0; iq1 < N; ++iq1) {
        std::vector<uint16_t> keys, vals;
        const uint16_t* mp = (const uint16_t*)((const char*)mask->data + iq1 * mask->nb[1]);
        int nkeys = 0;
        for (int ic = 0; ic < nkv; ++ic) {
            if (gqa_h2f(mp[ic]) == -INFINITY) continue;
            const uint16_t *kd = (const uint16_t*)((const char*)k->data + ic * k->nb[1]), *vd = (const uint16_t*)((const char*)v->data + ic * v->nb[1]);
            keys.insert(keys.end(), kd, kd + D); vals.insert(vals.end(), vd, vd + D); nkeys++;
        }
        std::vector<float> host(heads * D), glibc(heads * D), got(heads * D);
        for (int h = 0; h < heads; ++h) {
            const float* pq = qbase + ((size_t)iq1 * heads + h) * D;
            gqa_head(pq, keys.data(), vals.data(), nkeys, D, scale, host_exp, &host[h * D]);
            gqa_head(pq, keys.data(), vals.data(), nkeys, D, scale, glibc_exp, &glibc[h * D]);
            memcpy(&got[h * D], (const float*)t->data + (h + (size_t)iq1 * t->ne[1]) * D, sizeof(float) * D);
            for (int d = 0; d < D; ++d) {
                host_mismatch += memcmp(&host[h * D + d], &got[h * D + d], 4) != 0;
                glibc_differs += memcmp(&glibc[h * D + d], &got[h * D + d], 4) != 0;
                const float f = pq[d];                       // conversion helpers against the runtime's
                conversion_mismatch += gqa_f2h(f) != ggml_fp32_to_fp16(f);
            }
            values += D;
        }
        nodes++;
        if (N == 1 && dump_steps.count(graph_index)) {
            const int32_t head[5] = {layer, graph_index, heads, D, nkeys};
            fwrite("GQA1", 1, 4, fixture); fwrite(head, 4, 5, fixture); fwrite(&scale, 4, 1, fixture);
            fwrite(qbase, 4, (size_t)heads * D, fixture);
            fwrite(keys.data(), 2, keys.size(), fixture); fwrite(vals.data(), 2, vals.size(), fixture);
            fwrite(got.data(), 4, got.size(), fixture); fwrite(glibc.data(), 4, glibc.size(), fixture);
            records++;
        }
    }
    return true;
}

int main(int argc, char** argv) try {
    if (argc < 6) throw std::runtime_error("usage: dump MODEL TOKENS PROMPT OUT.bin STEP...");
    const int limit = atoi(argv[2]);
    for (int i = 5; i < argc; ++i) dump_steps.insert(atoi(argv[i]));
    fixture = fopen(argv[4], "wb");
    llama_backend_init();
    auto mp = llama_model_default_params(); mp.n_gpu_layers = 0;
    auto* model = llama_model_load_from_file(argv[1], mp);
    if (!model) throw std::runtime_error("model load failed");
    auto cp = llama_context_default_params();
    cp.n_ctx = 512; cp.n_batch = 128; cp.n_ubatch = 128; cp.n_threads = 4; cp.n_threads_batch = 4; cp.cb_eval = callback;
    auto* ctx = llama_init_from_model(model, cp);
    const auto* vocab = llama_model_get_vocab(model);
    auto* sampler = llama_sampler_init_greedy();
    std::string text = argv[3];
    std::vector<llama_token> prompt(128);
    int n = llama_tokenize(vocab, text.data(), text.size(), prompt.data(), prompt.size(), true, false);
    prompt.resize(n);
    graph_index = 0;
    if (llama_decode(ctx, llama_batch_get_one(prompt.data(), n)) != 0) throw std::runtime_error("forward failed");
    int produced = 0;
    for (int i = 0; i < limit; ++i) {
        auto token = llama_sampler_sample(sampler, ctx, -1);
        if (llama_vocab_is_eog(vocab, token)) break;
        produced++;
        graph_index++;
        if (i + 1 < limit && llama_decode(ctx, llama_batch_get_one(&token, 1)) != 0) throw std::runtime_error("forward failed");
    }
    fclose(fixture);
    printf("{\"prompt_tokens\":%d,\"output_tokens\":%d,\"attention_queries\":%ld,\"values\":%ld,"
           "\"model_with_host_exp_bit_mismatches\":%ld,\"values_changed_by_glibc_exp\":%ld,"
           "\"fp16_conversion_mismatches\":%ld,\"fixture_records\":%ld}\n",
           n, produced, nodes, values, host_mismatch, glibc_differs, conversion_mismatch, records);
    return 0;
} catch (const std::exception& err) { fprintf(stderr, "%s\n", err.what()); return 1; }
