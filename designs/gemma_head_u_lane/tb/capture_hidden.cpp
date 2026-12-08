// Capture the head input (640 float32) at every generated position of a real
// run of the pinned model. Links the local board-form runtime; test input only.
//   capture_hidden MODEL TOKENS PROMPT OUT.bin    (stdout: argmax tokens)
#include "llama.h"
#include "ggml.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>
static std::vector<float> head_x; static bool have = false;
static bool callback(ggml_tensor* t, bool ask, void*) {
    const ggml_tensor* w = t->src[0];
    const bool head = t->op == GGML_OP_MUL_MAT && w && !strcmp(w->name, "token_embd.weight");
    if (ask) return head;
    if (head) { const int B = (int)t->ne[1]; const float* x = (const float*)t->src[1]->data + (size_t)(B - 1) * 640; head_x.assign(x, x + 640); have = true; }
    return true;
}
int main(int argc, char** argv) try {
    if (argc != 5) throw std::runtime_error("usage: capture_hidden MODEL TOKENS PROMPT OUT.bin");
    llama_backend_init();
    auto mp = llama_model_default_params(); mp.n_gpu_layers = 0;
    auto* model = llama_model_load_from_file(argv[1], mp);
    if (!model) throw std::runtime_error("model load failed");
    const auto* vocab = llama_model_get_vocab(model);
    auto cp = llama_context_default_params();
    cp.n_ctx = 512; cp.n_batch = 128; cp.n_ubatch = 128; cp.n_threads = 3; cp.n_threads_batch = 3; cp.cb_eval = callback;
    auto* ctx = llama_init_from_model(model, cp);
    auto* sampler = llama_sampler_init_greedy();
    std::string text = argv[3];
    std::vector<llama_token> prompt(128);
    int n = llama_tokenize(vocab, text.data(), text.size(), prompt.data(), prompt.size(), true, false);
    prompt.resize(n);
    FILE* out = fopen(argv[4], "wb");
    if (!out) throw std::runtime_error("cannot write");
    if (llama_decode(ctx, llama_batch_get_one(prompt.data(), n)) != 0) throw std::runtime_error("forward failed");
    for (int i = 0; i < atoi(argv[2]); ++i) {
        auto token = llama_sampler_sample(sampler, ctx, -1);
        if (!have) throw std::runtime_error("no head node");
        fwrite(head_x.data(), 4, 640, out); have = false; printf("%d\n", token);
        if (i + 1 < atoi(argv[2]) && llama_decode(ctx, llama_batch_get_one(&token, 1)) != 0) throw std::runtime_error("forward failed");
    }
    fclose(out); return 0;
} catch (const std::exception& e) { fprintf(stderr, "%s\n", e.what()); return 1; }
