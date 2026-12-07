// Exact-replay check (contract C): recompute operator outputs of the pinned
// llama.cpp run with scalar arithmetic that hardware can reproduce (IEEE
// float32/float64 add, multiply, divide, square root, int-to-float, FP16
// conversion, one 65,536-entry table) and compare bit for bit. Nothing is
// overwritten. See ../spec.md and README.md.
#include "llama.h"
#include "ggml.h"
#include "../attention-exact/attention_exact.h"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

extern "C" ggml_fp16_t ggml_table_gelu_f16[1 << 16];     // runtime table; a ROM image in hardware

struct Count { long nodes = 0, values = 0, mismatches = 0, skipped_nodes = 0; };
static std::map<std::string, Count> counts;
static std::map<std::string, long> not_modelled;
// Output buffers are reused in place by the graph allocator, so an operand can be
// overwritten before its consumer's callback runs. Keep a copy of every float node.
static std::map<const ggml_tensor*, std::vector<float>> snapshot;
static const float* value_of(const ggml_tensor* t) {
    auto it = snapshot.find(t);
    return it != snapshot.end() ? it->second.data() : (const float*)t->data;
}
static void keep(const ggml_tensor* t) {
    if (t->type == GGML_TYPE_F32 && ggml_is_contiguous(t)) {
        const float* d = (const float*)t->data;
        snapshot[t].assign(d, d + ggml_nelements(t));
    }
}

static bool same(const float* a, const float* b, size_t n, long& bad) {
    for (size_t i = 0; i < n; ++i) bad += memcmp(a + i, b + i, 4) != 0;
    return true;
}

// ---- Q8_0 matrix product, order of the armv8-a kernel (no dot-product extension)
static void q8_product(const uint8_t* weights, const float* x, int n, int rows, float* out) {
    const int blocks = n / 32;
    std::vector<int8_t> xq(n);
    std::vector<float> xd(blocks);
    for (int b = 0; b < blocks; ++b) {
        float amax = 0;
        for (int i = 0; i < 32; ++i) amax = std::max(amax, std::fabs(x[32 * b + i]));
        const float d = amax / 127.0f, id = d ? 1.0f / d : 0.0f;
        xd[b] = ggml_fp16_to_fp32(ggml_fp32_to_fp16(d));
        for (int i = 0; i < 32; ++i) xq[32 * b + i] = (int8_t)std::nearbyintf(x[32 * b + i] * id);
    }
    const size_t stride = (size_t)blocks * 34;
    for (int r = 0; r < rows; ++r) {
        const uint8_t* row = weights + (size_t)r * stride;
        float acc[2][4] = {{0, 0, 0, 0}, {0, 0, 0, 0}};
        for (int b = 0; b < blocks; ++b) {
            uint16_t ws; memcpy(&ws, row + 34 * b, 2);
            const int8_t* wq = (const int8_t*)row + 34 * b + 2;
            const int8_t* aq = &xq[32 * b];
            int32_t lane[4] = {0, 0, 0, 0};
            for (int i = 0; i < 32; ++i) lane[(i % 8) / 2] += (int32_t)wq[i] * aq[i];
            const float scale = ggml_fp16_to_fp32(ws) * xd[b];
            for (int l = 0; l < 4; ++l) {
                const float term = (float)lane[l] * scale;       // separate multiply, then add
                acc[b & 1][l] = acc[b & 1][l] + term;
            }
        }
        const float even = (acc[0][0] + acc[0][1]) + (acc[0][2] + acc[0][3]);
        const float odd  = (acc[1][0] + acc[1][1]) + (acc[1][2] + acc[1][3]);
        out[r] = even + odd;
    }
}

static bool plain(const ggml_tensor* t);
static int rope_variant, attn_variant;   // see README.md

// ---- RoPE: the cosine and sine table per position comes from the host (libm); the rotation is
// two multiplies and one add or subtract per output, not fused.
static bool rope(const ggml_tensor* t, const float* x, float* out) {
    const int32_t* op = (const int32_t*)t->op_params;
    const int n_dims = op[1], mode = op[2];
    float freq_base, freq_scale, ext_factor, attn_factor;
    memcpy(&freq_base, op + 5, 4); memcpy(&freq_scale, op + 6, 4); memcpy(&ext_factor, op + 7, 4); memcpy(&attn_factor, op + 8, 4);
    if (ext_factor != 0.0f || (mode & GGML_ROPE_TYPE_MROPE) || t->src[2]) return false;
    const bool neox = mode & GGML_ROPE_TYPE_NEOX;
    const int64_t ne0 = t->ne[0], ne1 = t->ne[1], ne2 = t->ne[2];
    if (t->ne[3] != 1 || n_dims > ne0) return false;
    const float theta_scale = powf(freq_base, -2.0f / n_dims);
    const int32_t* pos = (const int32_t*)t->src[1]->data;
    std::vector<float> cache(ne0);
    for (int64_t i2 = 0; i2 < ne2; ++i2) {
        float theta = (float)(int64_t)pos[i2];
        for (int64_t i0 = 0; i0 < ne0; i0 += 2) {            // host side
            const float angle = freq_scale * theta;
            cache[i0] = cosf(angle) * attn_factor;
            cache[i0 + 1] = sinf(angle) * attn_factor;
            theta *= theta_scale;
        }
        for (int64_t i1 = 0; i1 < ne1; ++i1) {               // hardware side
            const float* src = x + (i2 * ne1 + i1) * ne0;
            float* dst = out + (i2 * ne1 + i1) * ne0;
            for (int64_t i0 = 0; i0 < n_dims; i0 += 2) {
                const float c = cache[i0], sn = cache[i0 + 1];
                const int64_t a0 = neox ? i0 / 2 : i0, a1 = neox ? i0 / 2 + n_dims / 2 : i0 + 1;
                const float x0 = src[a0], x1 = src[a1];
                const float p0 = x0 * c, p1 = x1 * sn, p2 = x0 * sn, p3 = x1 * c;
                switch (rope_variant) {
                    case 0: dst[a0] = p0 - p1;            dst[a1] = p2 + p3;            break;
                    case 1: dst[a0] = fmaf(x0, c, -p1);   dst[a1] = fmaf(x0, sn, p3);   break;
                    case 2: dst[a0] = fmaf(x0, c, -p1);   dst[a1] = fmaf(x1, c, p2);    break;
                    case 3: dst[a0] = fmaf(-x1, sn, p0);  dst[a1] = fmaf(x0, sn, p3);   break;
                    default: dst[a0] = fmaf(-x1, sn, p0); dst[a1] = fmaf(x1, c, p2);    break;
                }
            }
            for (int64_t i0 = n_dims; i0 < ne0; ++i0) dst[i0] = src[i0];
        }
    }
    return true;
}

// ---- attention: FP16 query, FP16 keys and values, float32 fused multiply-add dot with four
// 4-lane accumulators, running-maximum softmax with expf, FP16 value accumulator.
static inline float h2f(ggml_fp16_t h) { return ggml_fp16_to_fp32(h); }
static bool attention(const ggml_tensor* t, float* out) {
    const ggml_tensor *q = t->src[0], *k = t->src[1], *v = t->src[2], *mask = t->src[3];
    if (t->src[4] || k->type != GGML_TYPE_F16 || v->type != GGML_TYPE_F16 || q->type != GGML_TYPE_F32) return false;
    float scale, max_bias, softcap;
    memcpy(&scale, t->op_params, 4); memcpy(&max_bias, (const char*)t->op_params + 4, 4); memcpy(&softcap, (const char*)t->op_params + 8, 4);
    if (max_bias != 0.0f || softcap != 0.0f) return false;
    const int64_t D = k->ne[0], N = q->ne[1], heads = q->ne[2], nkv = k->ne[1];
    if (D % 16 || v->ne[0] != D || k->ne[2] != 1 || v->ne[2] != 1 || q->ne[3] != 1) return false;
    // The query is a permuted view of a contiguous [D, heads, N] node whose buffer may be reused.
    const ggml_tensor* base = q;
    while (base->view_src) base = base->view_src;
    if (snapshot.find(base) == snapshot.end() || base->ne[0] != D || base->ne[1] != heads || q->view_offs != 0) return false;
    const float* qbase = snapshot[base].data();
    std::vector<ggml_fp16_t> qh(D), acc(D);
    for (int64_t iq1 = 0; iq1 < N; ++iq1) for (int64_t h = 0; h < heads; ++h) {
        const float* pq = qbase + (iq1 * heads + h) * D;
        for (int64_t d = 0; d < D; ++d) qh[d] = ggml_fp32_to_fp16(pq[d]);
        std::fill(acc.begin(), acc.end(), ggml_fp32_to_fp16(0.0f));
        const ggml_fp16_t* mp = mask ? (const ggml_fp16_t*)((const char*)mask->data + iq1 * mask->nb[1] + (h % mask->ne[2]) * mask->nb[2]) : nullptr;
        float S = 0.0f, M = -INFINITY;
        for (int64_t ic = 0; ic < nkv; ++ic) {
            const float mv = mp ? 1.0f * h2f(mp[ic]) : 0.0f;
            if (mv == -INFINITY) continue;
            const ggml_fp16_t* kd = (const ggml_fp16_t*)((const char*)k->data + ic * k->nb[1]);
            float sum[4][4] = {};
            for (int64_t i = 0; i < D; i += 16)
                for (int j = 0; j < 4; ++j)
                    for (int l = 0; l < 4; ++l)
                        sum[j][l] = fmaf(h2f(kd[i + 4 * j + l]), h2f(qh[i + 4 * j + l]), sum[j][l]);
            float r[4];
            for (int l = 0; l < 4; ++l) { const float a = sum[0][l] + sum[2][l], b = sum[1][l] + sum[3][l]; r[l] = a + b; }
            float sc = (r[0] + r[1]) + (r[2] + r[3]);
            sc = sc * scale;
            sc += mv;
            const float Mold = M;
            float ms = 1.0f, vs = 1.0f;
            const ggml_fp16_t* vd = (const ggml_fp16_t*)((const char*)v->data + ic * v->nb[1]);
            if (sc > M) {
                M = sc;
                ms = expf(Mold - M);
                for (int64_t d = 0; d < D; ++d) acc[d] = ggml_fp32_to_fp16(h2f(acc[d]) * ms);
            } else {
                vs = expf(sc - M);
            }
            for (int64_t d = 0; d < D; ++d) acc[d] = ggml_fp32_to_fp16(fmaf(h2f(vd[d]), vs, h2f(acc[d])));
            const float sm = S * ms;
            S = attn_variant ? fmaf(S, ms, vs) : sm + vs;
        }
        const float inv = 1.0f / S;
        float* dst = out + (h + iq1 * t->ne[1]) * D;
        for (int64_t d = 0; d < D; ++d) dst[d] = h2f(acc[d]) * inv;
    }
    return true;
}

static bool plain(const ggml_tensor* t) { return t->type == GGML_TYPE_F32 && ggml_is_contiguous(t); }

static std::string label(const ggml_tensor* t) {
    if (t->op == GGML_OP_MUL_MAT && t->src[0]->type == GGML_TYPE_Q8_0) {
        const std::string n = t->src[0]->name;
        if (n == "token_embd.weight") return "q8_product.head";
        const size_t a = n.find('.', 4), b = n.rfind(".weight");
        return "q8_product." + n.substr(a + 1, b - a - 1);
    }
    return ggml_op_desc(t);
}

// ---- added in exact_board2: SET_ROWS, CPY and same-type GET_ROWS, compared bit for bit
static const char* at(const ggml_tensor* t, int64_t k) {      // k-th element in logical order
    const int64_t i0 = k % t->ne[0]; k /= t->ne[0];
    const int64_t i1 = k % t->ne[1]; k /= t->ne[1];
    const int64_t i2 = k % t->ne[2]; k /= t->ne[2];
    return (const char*)t->data + i0 * t->nb[0] + i1 * t->nb[1] + i2 * t->nb[2] + k * t->nb[3];
}
static bool convert(ggml_type from, ggml_type to, const char* src, char* out, size_t& size) {
    if (from == GGML_TYPE_F32 && to == GGML_TYPE_F16) {
        float x; memcpy(&x, src, 4);
        const uint16_t h = gqa_f2h(x);                        // bit-level round to nearest even
        memcpy(out, &h, 2); size = 2; return true;
    }
    if (from == to && (from == GGML_TYPE_F32 || from == GGML_TYPE_F16)) {
        size = from == GGML_TYPE_F32 ? 4 : 2;
        memcpy(out, src, size); return true;
    }
    return false;
}
static void store(const ggml_tensor* t) {
    const ggml_tensor* a = t->src[0];
    char want[4]; size_t size = 0;
    if (t->op == GGML_OP_CPY) {
        Count& c = counts[std::string("CPY.") + ggml_type_name(a->type) + "_to_" + ggml_type_name(t->type)];
        const int64_t total = ggml_nelements(t);
        if (ggml_nelements(a) != total || !convert(a->type, t->type, at(a, 0), want, size)) { c.skipped_nodes++; return; }
        c.nodes++; c.values += total;
        for (int64_t k = 0; k < total; ++k) {
            convert(a->type, t->type, at(a, k), want, size);
            c.mismatches += memcmp(want, at(t, k), size) != 0;
        }
        return;
    }
    const ggml_tensor* idx = t->src[1];                       // SET_ROWS: float32 rows, int64 row numbers, cache
    Count& c = counts[std::string("SET_ROWS.") + ggml_type_name(a->type) + "_to_" + ggml_type_name(t->type)];
    if (a->type != GGML_TYPE_F32 || idx->type != GGML_TYPE_I64 || !convert(a->type, t->type, at(a, 0), want, size) ||
        a->ne[0] != t->ne[0] || a->ne[2] != t->ne[2] || a->ne[3] != t->ne[3]) { c.skipped_nodes++; return; }
    c.nodes++;
    for (int64_t i3 = 0; i3 < a->ne[3]; ++i3)
        for (int64_t i2 = 0; i2 < a->ne[2]; ++i2)
            for (int64_t i = 0; i < a->ne[1]; ++i) {
                int64_t row;
                memcpy(&row, (const char*)idx->data + i * idx->nb[0] + (i2 % idx->ne[1]) * idx->nb[1] + (i3 % idx->ne[2]) * idx->nb[2], 8);
                if (row < 0 || row >= t->ne[1]) { c.mismatches++; continue; }
                for (int64_t d = 0; d < a->ne[0]; ++d) {
                    convert(a->type, t->type, (const char*)a->data + d * a->nb[0] + i * a->nb[1] + i2 * a->nb[2] + i3 * a->nb[3], want, size);
                    c.mismatches += memcmp(want, (const char*)t->data + d * t->nb[0] + row * t->nb[1] + i2 * t->nb[2] + i3 * t->nb[3], size) != 0;
                    c.values++;
                }
            }
}

static bool callback(ggml_tensor* t, bool ask, void*) {
    if (ask) return true;                                     // visit every node
    switch (t->op) {
        case GGML_OP_MUL_MAT: case GGML_OP_RMS_NORM: case GGML_OP_MUL: case GGML_OP_ADD: case GGML_OP_SCALE:
        case GGML_OP_GLU: case GGML_OP_GET_ROWS:
            break;
        case GGML_OP_ROPE: case GGML_OP_FLASH_ATTN_EXT:
            break;
        case GGML_OP_SET_ROWS: case GGML_OP_CPY:
            store(t);                             // FP16 store of K and V, mask copy
            keep(t);
            return true;
        default:
            keep(t);
            return true;
    }
    std::string name = label(t);
    if (t->op == GGML_OP_GET_ROWS && t->src[0]->type != GGML_TYPE_Q8_0) {
        const ggml_tensor *src = t->src[0], *ids = t->src[1];
        Count& g = counts[name + "." + ggml_type_name(src->type) + "_to_" + ggml_type_name(t->type)];
        const size_t row_bytes = (size_t)src->nb[1];
        if (src->type != t->type || ids->type != GGML_TYPE_I32 || !ggml_is_contiguous(src) || !ggml_is_contiguous(t) ||
            src->ne[2] != 1 || src->ne[3] != 1) { g.skipped_nodes++; keep(t); return true; }
        const int64_t rows = ggml_nelements(ids);
        g.nodes++; g.values += rows * src->ne[0];
        const size_t el = row_bytes / (size_t)src->ne[0];
        for (int64_t r = 0; r < rows; ++r) {
            const int32_t id = ((const int32_t*)ids->data)[r];
            for (int64_t d = 0; d < src->ne[0]; ++d)
                g.mismatches += memcmp((const char*)src->data + id * row_bytes + d * el, (const char*)t->data + r * row_bytes + d * el, el) != 0;
        }
        keep(t);
        return true;
    }
    Count& c = counts[name];
    const ggml_tensor *a = t->src[0], *b = t->src[1];
    const size_t total = (size_t)ggml_nelements(t);
    std::vector<float> ref(total);
    const float* got = (const float*)t->data;
    bool done = false;
    if (t->op == GGML_OP_MUL_MAT && a->type == GGML_TYPE_Q8_0 && plain(b) && plain(t)) {
        const int n = (int)a->ne[0], rows = (int)a->ne[1], cols = (int)b->ne[1];
        for (int col = 0; col < cols; ++col)
            q8_product((const uint8_t*)a->data, value_of(b) + (size_t)col * n, n, rows, ref.data() + (size_t)col * rows);
        done = true;
    } else if (t->op == GGML_OP_RMS_NORM && plain(a) && plain(t)) {
        float eps; memcpy(&eps, t->op_params, 4);
        const int n = (int)a->ne[0];
        const float* x = value_of(a);
        for (size_t row = 0; row < total / n; ++row) {
            double sum = 0.0;                                   // float squares, double running sum, in index order
            for (int i = 0; i < n; ++i) { const float sq = x[row * n + i] * x[row * n + i]; sum += (double)sq; }
            const float mean = (float)(sum / n);
            const float scale = 1.0f / sqrtf(mean + eps);
            for (int i = 0; i < n; ++i) ref[row * n + i] = x[row * n + i] * scale;
        }
        done = true;
    } else if ((t->op == GGML_OP_MUL || t->op == GGML_OP_ADD) && plain(a) && plain(b) && plain(t) && a->ne[0] == b->ne[0]) {
        const size_t nb = (size_t)ggml_nelements(b);
        const float *x = value_of(a), *y = value_of(b);
        for (size_t i = 0; i < total; ++i) ref[i] = t->op == GGML_OP_MUL ? x[i] * y[i % nb] : x[i] + y[i % nb];
        done = true;
    } else if (t->op == GGML_OP_SCALE && plain(a) && plain(t)) {
        float s, bias; memcpy(&s, t->op_params, 4); memcpy(&bias, (const char*)t->op_params + 4, 4);
        const float* x = value_of(a);
        for (size_t i = 0; i < total; ++i) { const float m = x[i] * s; ref[i] = bias != 0.0f ? m + bias : m; }
        done = true;
    } else if (t->op == GGML_OP_GLU && ggml_get_glu_op(t) == GGML_GLU_OP_GEGLU && b && plain(a) && plain(b) && plain(t)) {
        const float *x = value_of(a), *g = value_of(b);
        for (size_t i = 0; i < total; ++i) {
            if (x[i] <= -10.0f) ref[i] = 0.0f;
            else if (x[i] >= 10.0f) ref[i] = x[i] * g[i];
            else {
                uint16_t idx; const ggml_fp16_t h = ggml_fp32_to_fp16(x[i]); memcpy(&idx, &h, 2);
                ref[i] = ggml_fp16_to_fp32(ggml_table_gelu_f16[idx]) * g[i];
            }
        }
        done = true;
    } else if (t->op == GGML_OP_GET_ROWS && a->type == GGML_TYPE_Q8_0 && plain(t)) {
        const int n = (int)a->ne[0];
        const int32_t* ids = (const int32_t*)b->data;
        for (size_t row = 0; row < total / n; ++row) {
            const uint8_t* w = (const uint8_t*)a->data + (size_t)ids[row] * (n / 32) * 34;
            for (int blk = 0; blk < n / 32; ++blk) {
                uint16_t ws; memcpy(&ws, w + 34 * blk, 2);
                const float d = ggml_fp16_to_fp32(ws);
                for (int i = 0; i < 32; ++i) ref[row * n + 32 * blk + i] = (float)(int8_t)w[34 * blk + 2 + i] * d;
            }
        }
        done = true;
    }
    else if ((t->op == GGML_OP_ROPE && plain(a) && plain(t)) || (t->op == GGML_OP_FLASH_ATTN_EXT && plain(t))) {
        const bool is_rope = t->op == GGML_OP_ROPE;
        for (int v = 0; v < (is_rope ? 5 : 2); ++v) {                // every candidate, counted separately
            if (is_rope) { rope_variant = v; done = rope(t, value_of(a), ref.data()); }
            else { attn_variant = v; done = attention(t, ref.data()); }
            Count& cv = counts[name + (is_rope ? ".candidate_" : ".denominator_candidate_") + std::to_string(v)];
            if (!done) { cv.skipped_nodes++; continue; }
            cv.nodes++; cv.values += (long)total;
            same(ref.data(), got, total, cv.mismatches);
        }
        keep(t);
        return true;
    }
    if (!done) { c.skipped_nodes++; keep(t); return true; }
    c.nodes++; c.values += (long)total;
    same(ref.data(), got, total, c.mismatches);
    keep(t);
    return true;
}

int main(int argc, char** argv) try {
    if (argc < 5 || (argc - 3) % 2) throw std::runtime_error("usage: exact MODEL TOKENS (NAME PROMPT)...");
    const int limit = atoi(argv[2]);
    llama_backend_init();
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    auto* model = llama_model_load_from_file(argv[1], mp);
    if (!model) throw std::runtime_error("model load failed");
    const auto* vocab = llama_model_get_vocab(model);
    printf("{\"token_limit\":%d,\"prompts\":{", limit);
    for (int p = 3; p < argc; p += 2) {
        counts.clear(); not_modelled.clear();
        auto cp = llama_context_default_params();
        cp.n_ctx = 512; cp.n_batch = 128; cp.n_ubatch = 128; cp.n_threads = 4; cp.n_threads_batch = 4;
        cp.cb_eval = callback;
        auto* ctx = llama_init_from_model(model, cp);
        auto* sampler = llama_sampler_init_greedy();
        std::string text = argv[p + 1];
        std::vector<llama_token> prompt(128), output;
        int n = llama_tokenize(vocab, text.data(), text.size(), prompt.data(), prompt.size(), true, false);
        prompt.resize(n);
        if (llama_decode(ctx, llama_batch_get_one(prompt.data(), n)) != 0) throw std::runtime_error("forward failed");
        for (int i = 0; i < limit; ++i) {
            auto token = llama_sampler_sample(sampler, ctx, -1);
            if (llama_vocab_is_eog(vocab, token)) break;
            output.push_back(token);
            if (i + 1 < limit && llama_decode(ctx, llama_batch_get_one(&token, 1)) != 0) throw std::runtime_error("forward failed");
        }
        llama_synchronize(ctx);
        printf("%s\"%s\":{\"prompt_tokens\":%d,\"output_tokens\":%zu,\"operators\":{", p > 3 ? "," : "", argv[p], n, output.size());
        bool first = true;
        for (auto& [name, c] : counts) {
            printf("%s\"%s\":{\"nodes\":%ld,\"values\":%ld,\"bit_mismatches\":%ld,\"nodes_not_checked\":%ld}", first ? "" : ",",
                   name.c_str(), c.nodes, c.values, c.mismatches, c.skipped_nodes);
            first = false;
        }
        printf("},\"not_modelled_nodes\":{");
        first = true;
        for (auto& [name, k] : not_modelled) { printf("%s\"%s\":%ld", first ? "" : ",", name.c_str(), k); first = false; }
        printf("}}");
        fflush(stdout);
        llama_sampler_free(sampler);
        llama_free(ctx);
    }
    printf("}}\n");
    return 0;
} catch (const std::exception& err) {
    fprintf(stderr, "%s\n", err.what());
    return 1;
}
