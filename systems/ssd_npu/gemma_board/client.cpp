#include "llama.h"
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <exception>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

using Clock = std::chrono::steady_clock;
static double seconds(Clock::time_point a, Clock::time_point b) {
    return std::chrono::duration<double>(b-a).count();
}
static void ids(const std::vector<llama_token>& values) {
    std::cout << '[';
    for (size_t i = 0; i < values.size(); ++i) {
        if (i) std::cout << ',';
        std::cout << values[i];
    }
    std::cout << ']';
}
static void forward(llama_context* ctx, llama_token* tokens, int count) {
    if (llama_decode(ctx, llama_batch_get_one(tokens, count)) != 0)
        throw std::runtime_error("model forward failed");
}
int main(int argc, char** argv) try {
    if (argc != 5) throw std::runtime_error("usage: client MODEL THREADS PROMPT COUNT");
    const int threads = std::stoi(argv[2]), limit = std::stoi(argv[4]);
    if (threads < 1 || limit < 1 || limit > 64) throw std::runtime_error("invalid arguments");
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    llama_backend_init();
    auto* model = llama_model_load_from_file(argv[1], mp);
    if (!model) throw std::runtime_error("model load failed");
    auto cp = llama_context_default_params();
    cp.n_ctx = 256; cp.n_batch = 128; cp.n_ubatch = 128;
    cp.n_threads = threads; cp.n_threads_batch = threads;
    auto* ctx = llama_init_from_model(model, cp);
    if (!ctx) throw std::runtime_error("context init failed");
    const auto* vocab = llama_model_get_vocab(model);
    auto* sampler = llama_sampler_init_greedy();
    llama_token warm = llama_vocab_bos(vocab);
    forward(ctx, &warm, 1);
    llama_synchronize(ctx);
    llama_memory_clear(llama_get_memory(ctx), true);
    const std::string input(argv[3]);
    std::vector<llama_token> prompt(128), output;
    std::string consumer;
    auto start = Clock::now();
    int n = llama_tokenize(vocab, input.data(), input.size(), prompt.data(), prompt.size(), true, false);
    if (n <= 0 || n > 128) throw std::runtime_error("invalid prompt size");
    prompt.resize(n);
    auto prefill_start = Clock::now();
    forward(ctx, prompt.data(), n);
    llama_synchronize(ctx);
    auto prefill_end = Clock::now(), first = prefill_end;
    bool eog = false;
    for (int i = 0; i < limit; ++i) {
        auto token = llama_sampler_sample(sampler, ctx, -1);
        if (llama_vocab_is_eog(vocab, token)) { eog = true; break; }
        char piece[256];
        int len = llama_token_to_piece(vocab, token, piece, sizeof(piece), 0, false);
        if (len < 0) throw std::runtime_error("token piece exceeds buffer");
        consumer.append(piece, len);
        output.push_back(token);
        if (i == 0) first = Clock::now();
        if (i+1 < limit) forward(ctx, &token, 1);
    }
    auto end = Clock::now();
    std::cout << std::setprecision(12) << "{\"threads\":" << threads << ",\"prompt_ids\":";
    ids(prompt);
    std::cout << ",\"output_ids\":"; ids(output);
    std::cout << ",\"delivered_hex\":\"";
    for (unsigned char ch : consumer) std::cout << std::hex << std::setw(2) << std::setfill('0') << int(ch);
    std::cout << std::dec << "\",\"eog\":" << (eog ? "true":"false")
              << ",\"prefill_s\":" << seconds(prefill_start, prefill_end)
              << ",\"ttft_s\":" << seconds(start, first)
              << ",\"elapsed_s\":" << seconds(start, end) << "}\n";
    llama_sampler_free(sampler); llama_free(ctx); llama_model_free(model); llama_backend_free();
    return 0;
} catch (const std::exception& err) {
    std::cerr << err.what() << '\n'; return 1;
}
