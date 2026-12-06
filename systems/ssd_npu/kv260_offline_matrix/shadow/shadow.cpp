// Software shadow: overwrite selected layer-0 MUL_MAT results with the RTL's
// fixed-point values while the pinned llama.cpp runs greedy decode. See spec.md.
#include "llama.h"
#include "ggml.h"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

struct Group { long calls = 0, values = 0, bit_equal = 0; double max_abs = 0, max_abs_q40 = 0; };
static std::map<std::string, Group> groups;
static std::map<std::string, Group> first_decode;   // decode graph 1 only, for SH-8
static int graph_index;
static bool replace_ffn, replace_qkv, control;
struct Tap { uint64_t float_hash, quantized_hash; };
static std::map<std::string, std::vector<Tap>> taps;      // per decode graph, in order

static uint64_t fnv(const void* data, size_t n, uint64_t h = 1469598103934665603ull) {
    const uint8_t* p = (const uint8_t*)data;
    for (size_t i = 0; i < n; ++i) h = (h ^ p[i]) * 1099511628211ull;
    return h;
}

static void quantize(const float* x, int n, std::vector<uint8_t>& bytes) {   // llama.cpp quantize_row_q8_0
    bytes.resize((size_t)n / 32 * 34);
    for (int b = 0; b < n / 32; ++b) {
        float amax = 0;
        for (int i = 0; i < 32; ++i) amax = std::max(amax, std::fabs(x[32 * b + i]));
        const float d = amax / 127.0f, id = d ? 1.0f / d : 0.0f;
        const uint16_t h = ggml_fp32_to_fp16(d);
        memcpy(&bytes[34 * b], &h, 2);
        for (int i = 0; i < 32; ++i) bytes[34 * b + 2 + i] = (uint8_t)(int8_t)std::nearbyintf(x[32 * b + i] * id);
    }
}

static const char* tap_name(const ggml_tensor* t) {
    if (t->op != GGML_OP_MUL_MAT || !t->src[0] || !t->src[1]) return nullptr;
    const char* w = t->src[0]->name;
    return (!strcmp(w, "blk.0.ffn_down.weight") || !strcmp(w, "blk.0.attn_output.weight")) ? w : nullptr;
}

static int kind(const ggml_tensor* t) {             // 0 none, 1 ffn, 2 qkv
    if (t->op != GGML_OP_MUL_MAT || !t->src[0] || !t->src[1]) return 0;
    const char* w = t->src[0]->name;
    if (!strcmp(w, "blk.0.ffn_gate.weight") || !strcmp(w, "blk.0.ffn_up.weight")) return 1;
    if (!strcmp(w, "blk.0.attn_q.weight") || !strcmp(w, "blk.0.attn_k.weight") || !strcmp(w, "blk.0.attn_v.weight")) return 2;
    return 0;
}

static void half(uint16_t h, int& sign, int64_t& man, int& expo) {
    sign = h >> 15;
    int e = (h >> 10) & 31, f = h & 1023;
    if (e == 31) throw std::runtime_error("non-finite scale");
    man = e ? 1024 + f : f;
    expo = e ? e : 1;
}

static int64_t floor_shift(__int128 value, int shift) {   // floor(value * 2^shift)
    __int128 r = shift >= 0 ? value << shift : value >> -shift;   // arithmetic shift floors
    if (r > INT64_MAX || r < INT64_MIN) throw std::runtime_error("term overflow");
    return (int64_t)r;
}

static void shadow(const uint8_t* weights, const float* x, int rows, float* out, double* q40) {
    uint16_t xs[20]; int8_t xq[640];
    for (int b = 0; b < 20; ++b) {                 // llama.cpp quantize_row_q8_0
        float amax = 0;
        for (int i = 0; i < 32; ++i) amax = std::max(amax, std::fabs(x[32 * b + i]));
        const float d = amax / 127.0f, id = d ? 1.0f / d : 0.0f;
        xs[b] = ggml_fp32_to_fp16(d);
        for (int i = 0; i < 32; ++i) xq[32 * b + i] = (int8_t)std::nearbyintf(x[32 * b + i] * id);
    }
    for (int r = 0; r < rows; ++r) {
        const uint8_t* row = weights + (size_t)r * 680;
        int64_t value = 0;
        for (int b = 0; b < 20; ++b) {
            uint16_t ws; memcpy(&ws, row + 34 * b, 2);
            const int8_t* wq = (const int8_t*)row + 34 * b + 2;
            int32_t s = 0;
            for (int i = 0; i < 32; ++i) s += (int32_t)wq[i] * xq[32 * b + i];
            int sw, sx, ew, ex; int64_t mw, mx;
            half(ws, sw, mw, ew); half(xs[b], sx, mx, ex);
            __int128 p = (__int128)s * mw * mx;
            if (sw != sx) p = -p;
            if (__builtin_add_overflow(value, floor_shift(p, ew + ex - 10), &value)) throw std::runtime_error("row overflow");
        }
        q40[r] = (double)value * 0x1p-40;
        out[r] = (float)q40[r];
    }
}

static bool callback(ggml_tensor* t, bool ask, void*) {
    const int k = kind(t);
    if (ask) return k != 0 || tap_name(t);
    if (const char* name = tap_name(t)) {
        const ggml_tensor* x = t->src[1];
        if (graph_index > 0 && x->ne[1] == 1 && x->type == GGML_TYPE_F32) {
            std::vector<uint8_t> q;
            quantize((const float*)x->data, (int)x->ne[0], q);
            taps[name].push_back({fnv(x->data, sizeof(float) * x->ne[0]), fnv(q.data(), q.size())});
        }
        return true;
    }
    if (!k) return true;
    const ggml_tensor *w = t->src[0], *x = t->src[1];
    if (w->type != GGML_TYPE_Q8_0 || x->type != GGML_TYPE_F32 || t->type != GGML_TYPE_F32 || w->ne[0] != 640 || x->ne[0] != 640)
        throw std::runtime_error("unexpected tensor");
    if (graph_index == 0 || x->ne[1] != 1) return true;          // decode graphs only
    const int rows = (int)w->ne[1];
    std::vector<float> fixed(rows);
    std::vector<double> q40(rows);
    shadow((const uint8_t*)w->data, (const float*)x->data, rows, fixed.data(), q40.data());
    float* cpu = (float*)t->data;
    for (Group* g : {&groups[w->name], graph_index == 1 ? &first_decode[w->name] : nullptr}) {
        if (!g) continue;
        g->calls++; g->values += rows;
        for (int i = 0; i < rows; ++i) {
            g->bit_equal += !memcmp(&cpu[i], &fixed[i], 4);
            g->max_abs = std::max(g->max_abs, std::fabs((double)cpu[i] - (double)fixed[i]));
            g->max_abs_q40 = std::max(g->max_abs_q40, std::fabs((double)cpu[i] - q40[i]));
        }
    }
    if (control) {      // not a shadow: proves that an overwrite at these nodes reaches the logits
        if (!strcmp(w->name, "blk.0.ffn_gate.weight") || !strcmp(w->name, "blk.0.attn_q.weight")) memset(cpu, 0, sizeof(float) * rows);
    } else if ((k == 1 && replace_ffn) || (k == 2 && replace_qkv)) memcpy(cpu, fixed.data(), sizeof(float) * rows);
    return true;
}

struct Run { std::vector<llama_token> prompt, output; std::vector<std::vector<float>> logits; std::map<std::string, std::vector<Tap>> taps; };

static Run run(llama_model* model, const std::string& text, int limit) {
    auto cp = llama_context_default_params();
    cp.n_ctx = 256; cp.n_batch = 128; cp.n_ubatch = 128; cp.n_threads = 4; cp.n_threads_batch = 4;
    cp.cb_eval = callback;
    auto* ctx = llama_init_from_model(model, cp);
    if (!ctx) throw std::runtime_error("context init failed");
    const auto* vocab = llama_model_get_vocab(model);
    const int n_vocab = llama_vocab_n_tokens(vocab);
    auto* sampler = llama_sampler_init_greedy();
    Run r; r.prompt.resize(128);
    int n = llama_tokenize(vocab, text.data(), text.size(), r.prompt.data(), r.prompt.size(), true, false);
    if (n <= 0) throw std::runtime_error("invalid prompt");
    r.prompt.resize(n);
    graph_index = 0;
    taps.clear();
    auto forward = [&](llama_token* tokens, int count) {
        if (llama_decode(ctx, llama_batch_get_one(tokens, count)) != 0) throw std::runtime_error("forward failed");
        llama_synchronize(ctx);
        graph_index++;
        const float* l = llama_get_logits_ith(ctx, -1);
        r.logits.emplace_back(l, l + n_vocab);
    };
    forward(r.prompt.data(), n);
    for (int i = 0; i < limit; ++i) {
        auto token = llama_sampler_sample(sampler, ctx, -1);
        if (llama_vocab_is_eog(vocab, token)) break;
        r.output.push_back(token);
        if (i + 1 < limit) forward(&token, 1);
    }
    r.taps = taps;
    llama_sampler_free(sampler);
    llama_free(ctx);
    return r;
}

static void ids(const char* key, const std::vector<llama_token>& v) {
    printf("\"%s\":[", key);
    for (size_t i = 0; i < v.size(); ++i) printf("%s%d", i ? "," : "", v[i]);
    printf("]");
}

static void print_groups(const char* key, const std::map<std::string, Group>& m) {
    printf("\"%s\":{", key);
    bool first = true;
    for (auto& [name, g] : m) {
        printf("%s\"%s\":{\"calls\":%ld,\"values\":%ld,\"float32_bit_equal\":%ld,\"max_abs_difference\":%.17g,\"max_abs_difference_before_float32_rounding\":%.17g}",
               first ? "" : ",", name.c_str(), g.calls, g.values, g.bit_equal, g.max_abs, g.max_abs_q40);
        first = false;
    }
    printf("}");
}

int main(int argc, char** argv) try {
    if (argc < 4 || (argc - 2) % 2) throw std::runtime_error("usage: shadow MODEL (NAME PROMPT)...");
    llama_backend_init();
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    auto* model = llama_model_load_from_file(argv[1], mp);
    if (!model) throw std::runtime_error("model load failed");
    const char* modes[] = {"baseline", "ffn", "qkv", "all", "control_zero_gate_and_q"};
    printf("{");
    for (int p = 2; p < argc; p += 2) {
        printf("%s\"%s\":{", p > 2 ? "," : "", argv[p]);
        Run base;
        for (int m = 0; m < 5; ++m) {
            replace_ffn = m == 1 || m == 3; replace_qkv = m == 2 || m == 3; control = m == 4;
            groups.clear(); first_decode.clear();
            Run r = run(model, argv[p + 1], 16);
            if (m == 0) base = r;
            size_t diverge = 0;
            while (diverge < r.output.size() && diverge < base.output.size() && r.output[diverge] == base.output[diverge]) diverge++;
            const bool same = diverge == base.output.size() && r.output.size() == base.output.size();
            printf("%s\"%s\":{", m ? "," : "", modes[m]);
            ids("prompt_ids", r.prompt); printf(","); ids("output_ids", r.output);
            printf(",\"tokens_equal_baseline\":%s,\"first_different_step\":%d,", same ? "true" : "false", same ? -1 : (int)diverge);
            print_groups("node_difference_from_cpu", groups); printf(",");
            print_groups("first_decode_graph", first_decode);
            printf(",\"next_quantized_input\":{");
            bool first_tap = true;
            for (auto& [name, list] : r.taps) {
                // Compared graph by graph while the token history agrees.
                long graphs = 0, float_differs = 0, quantized_differs = 0; int first_quantized = -1;
                const auto& ref = base.taps[name];
                for (size_t g = 0; g < list.size() && g < ref.size() && g + 1 <= diverge; ++g) {
                    graphs++;
                    float_differs += list[g].float_hash != ref[g].float_hash;
                    if (list[g].quantized_hash != ref[g].quantized_hash) { quantized_differs++; if (first_quantized < 0) first_quantized = (int)g + 1; }
                }
                printf("%s\"%s\":{\"decode_graphs_compared\":%ld,\"float_input_differs\":%ld,\"quantized_input_differs\":%ld,\"first_step_quantized_differs\":%d}",
                       first_tap ? "" : ",", name.c_str(), graphs, float_differs, quantized_differs, first_quantized);
                first_tap = false;
            }
            printf("}");
            printf(",\"steps\":[");
            for (size_t s = 0; s < r.logits.size(); ++s) {
                const auto& l = r.logits[s];
                int top = 0; float second = -INFINITY;
                for (size_t i = 1; i < l.size(); ++i) if (l[i] > l[top]) top = (int)i;
                for (size_t i = 0; i < l.size(); ++i) if ((int)i != top) second = std::max(second, l[i]);
                // History agrees through step s when the first s output tokens agree.
                const bool comparable = s < base.logits.size() && s <= diverge;
                double max_abs = 0; long changed = 0;
                if (comparable) for (size_t i = 0; i < l.size(); ++i) {
                    changed += memcmp(&l[i], &base.logits[s][i], 4) != 0;
                    max_abs = std::max(max_abs, std::fabs((double)l[i] - (double)base.logits[s][i]));
                }
                printf("%s{\"step\":%zu,\"substituted\":%s,\"top\":%d,\"margin\":%.9g,\"comparable\":%s,\"max_abs_logit_difference\":%.9g,\"logits_changed\":%ld}",
                       s ? "," : "", s, (s > 0 && m > 0) ? "true" : "false", top, l[top] - second,
                       comparable ? "true" : "false", max_abs, changed);
            }
            printf("]}");
        }
        printf("}");
    }
    printf("}\n");
    return 0;
} catch (const std::exception& err) {
    fprintf(stderr, "%s\n", err.what());
    return 1;
}
