// Capture the float inputs and outputs of selected MUL_MAT nodes while the
// pinned llama.cpp runs the frozen prompts with greedy decoding.
#include "llama.h"
#include "ggml.h"
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

static FILE* out;
static int graph_index;

static bool wanted(const ggml_tensor* t) {
    if (t->op != GGML_OP_MUL_MAT || !t->src[0] || !t->src[1]) return false;
    const char* w = t->src[0]->name;
    return strcmp(w, "blk.0.ffn_gate.weight") == 0 ||
           strcmp(w, "blk.0.ffn_up.weight") == 0 ||
           strcmp(w, "blk.0.attn_q.weight") == 0 ||
           strcmp(w, "blk.0.attn_k.weight") == 0 ||
           strcmp(w, "blk.0.attn_v.weight") == 0;
}

static bool observe(ggml_tensor* t, bool ask, void*) {
    if (ask) return wanted(t);
    if (!wanted(t)) return true;
    const ggml_tensor* x = t->src[1];
    if (x->type != GGML_TYPE_F32 || t->type != GGML_TYPE_F32)
        throw std::runtime_error("unexpected tensor type");
    char name[64] = {0};
    strncpy(name, t->src[0]->name, sizeof(name) - 1);
    int32_t header[5] = {graph_index, (int32_t)x->ne[0], (int32_t)x->ne[1],
                         (int32_t)t->ne[0], (int32_t)t->ne[1]};
    fwrite(name, 1, sizeof(name), out);
    fwrite(header, sizeof(int32_t), 5, out);
    fwrite(x->data, sizeof(float), (size_t)(x->ne[0] * x->ne[1]), out);
    fwrite(t->data, sizeof(float), (size_t)(t->ne[0] * t->ne[1]), out);
    return true;
}

static void forward(llama_context* ctx, llama_token* tokens, int count) {
    if (llama_decode(ctx, llama_batch_get_one(tokens, count)) != 0)
        throw std::runtime_error("model forward failed");
    llama_synchronize(ctx);
    graph_index++;
}

int main(int argc, char** argv) try {
    if (argc != 5) throw std::runtime_error("usage: capture MODEL PROMPT COUNT OUTPUT");
    const int limit = std::stoi(argv[3]);
    out = fopen(argv[4], "wb");
    if (!out) throw std::runtime_error("cannot open output");
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    llama_backend_init();
    auto* model = llama_model_load_from_file(argv[1], mp);
    if (!model) throw std::runtime_error("model load failed");
    auto cp = llama_context_default_params();
    cp.n_ctx = 256; cp.n_batch = 128; cp.n_ubatch = 128;
    cp.n_threads = 4; cp.n_threads_batch = 4;
    cp.cb_eval = observe;
    auto* ctx = llama_init_from_model(model, cp);
    if (!ctx) throw std::runtime_error("context init failed");
    const auto* vocab = llama_model_get_vocab(model);
    auto* sampler = llama_sampler_init_greedy();
    const std::string input(argv[2]);
    std::vector<llama_token> prompt(128), output;
    int n = llama_tokenize(vocab, input.data(), input.size(), prompt.data(), prompt.size(), true, false);
    if (n <= 0) throw std::runtime_error("invalid prompt");
    prompt.resize(n);
    forward(ctx, prompt.data(), n);
    for (int i = 0; i < limit; ++i) {
        auto token = llama_sampler_sample(sampler, ctx, -1);
        if (llama_vocab_is_eog(vocab, token)) break;
        output.push_back(token);
        if (i + 1 < limit) forward(ctx, &token, 1);
    }
    fclose(out);
    printf("{\"prompt_ids\":[");
    for (size_t i = 0; i < prompt.size(); ++i) printf("%s%d", i ? "," : "", prompt[i]);
    printf("],\"output_ids\":[");
    for (size_t i = 0; i < output.size(); ++i) printf("%s%d", i ? "," : "", output[i]);
    printf("]}\n");
    return 0;
} catch (const std::exception& err) {
    fprintf(stderr, "%s\n", err.what());
    return 1;
}
