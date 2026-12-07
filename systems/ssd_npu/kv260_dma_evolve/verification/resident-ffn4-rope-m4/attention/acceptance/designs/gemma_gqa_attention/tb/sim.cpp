#include "Vgemma_gqa_attention.h"
#include <cassert>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

static uint32_t u32(std::ifstream& in) {
    uint32_t x = 0;
    in.read(reinterpret_cast<char*>(&x), 4);
    if (!in) throw std::runtime_error("short case");
    return x;
}

int main(int argc, char** argv) {
    if (argc < 4 || argc > 6)
        throw std::runtime_error("sim case-dir list mode [out-dir] [gold-ext]");
    std::string dir = argv[1], name;
    std::ifstream list(argv[2]);
    int mode = std::stoi(argv[3]);
    std::string out_dir = (argc >= 5) ? argv[4] : dir;
    std::string gold_ext = (argc >= 6) ? argv[5] : "";
    std::filesystem::create_directories(out_dir);

    while (list >> name) {
        Vgemma_gqa_attention dut;
        std::ifstream fin(dir + "/" + name + ".bin", std::ios::binary);
        if (!fin) throw std::runtime_error("missing input " + name);
        unsigned pos = u32(fin), first = u32(fin), count = u32(fin), local = u32(fin);
        std::vector<uint32_t> query(1024), bank(size_t(count) * 256);
        for (auto& x : query) x = u32(fin);
        for (auto& x : bank) x = u32(fin);
        unsigned expected_first = (local && pos > 511) ? (pos - 511) : 0;
        unsigned rows = pos - expected_first + 1;

        auto tick = [&]() {
            dut.clk = 0; dut.eval();
            dut.clk = 1; dut.eval();
            dut.clk = 0; dut.eval();
        };
        dut.resetn = 0; dut.start = dut.in_valid = dut.out_ready = 0;
        tick(); tick();
        dut.resetn = 1; dut.start = 1;
        dut.query_position = pos; dut.cache_first = first; dut.cache_count = count; dut.local_window = local;
        tick(); dut.start = 0;

        std::vector<uint32_t> produced;
        produced.reserve(1024);
        unsigned qread = 0, kvread = 0, written = 0, ticks = 0;
        uint32_t held = 0;
        bool outstanding = false;

        while (!dut.done && ticks < 8000 + rows * 4800) {
            bool offer = (mode == 0) || ((ticks * 7 + 1) % 17 > 2);
            dut.in_valid = offer;
            if (dut.in_ready && dut.taking_kv) {
                assert(dut.key_position == expected_first + kvread / 256);
                dut.in_data = bank[(dut.key_position - first) * 256 + (kvread % 256)];
            } else {
                dut.in_data = (qread < 1024) ? query[qread] : 0;
            }
            dut.out_ready = (mode == 0) || ((ticks * 13) % 29 > 4);
            dut.eval();
            if (outstanding) assert(dut.out_valid && held == dut.out_data);
            outstanding = dut.out_valid && !dut.out_ready;
            held = dut.out_data;
            if (dut.in_ready && dut.in_valid) {
                if (dut.taking_kv) ++kvread;
                else ++qread;
            }
            if (dut.out_valid && dut.out_ready) {
                assert(dut.out_index == written);
                produced.push_back(dut.out_data);
                ++written;
            }
            tick();
            ++ticks;
        }
        if (dut.fault || !dut.done || qread != 1024 || kvread != rows * 256 || written != 1024 || dut.accepted_rows != rows) {
            std::cerr << name << " fault=" << +dut.fault << " rows=" << dut.accepted_rows
                      << " q=" << qread << " kv=" << kvread << " n=" << written << " ticks=" << ticks << "\n";
            return 2;
        }

        if (!out_dir.empty() && out_dir != "-") {
            std::ofstream out(out_dir + "/" + name + ".out" + std::to_string(mode), std::ios::binary);
            out.write(reinterpret_cast<const char*>(produced.data()), 4096);
        }
        if (!gold_ext.empty()) {
            std::ifstream gfin(dir + "/" + name + gold_ext, std::ios::binary);
            if (!gfin) throw std::runtime_error("missing gold " + dir + "/" + name + gold_ext);
            for (unsigned j = 0; j < 1024; ++j) {
                uint32_t expected_word = u32(gfin);
                if (produced[j] != expected_word) {
                    std::cerr << "MISMATCH " << name << " idx=" << j
                              << " got=0x" << std::hex << produced[j]
                              << " expected=0x" << expected_word << std::dec << "\n";
                    return 3;
                }
            }
        }

        std::cout << name << "," << rows << "," << qread << "," << kvread << "," << written << "," << ticks;
#ifdef GQA_COUNTERS
        assert(dut.active_cycles == ticks && dut.cache_beats == kvread && dut.kv_cycles >= kvread && dut.pv_cycles >= rows * 256);
        std::cout << "," << dut.kv_cycles << "," << dut.pv_cycles << "," << dut.cache_beats;
#endif
        std::cout << "\n";
    }
    return 0;
}
