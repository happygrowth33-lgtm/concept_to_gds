// Verilator harness: stream one quantized activation and a span of real
// token_embd.weight rows from the GGUF through kv_q8_head_tile.
//   replay MODEL.gguf TENSOR_OFFSET ACTIVATION.bin FIRST_ROW ROWS STALL_SEED
// Prints one JSON object with the tile outputs and the cycle count.
#include "Vkv_q8_head_tile.h"
#include "verilated.h"
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static const uint64_t ROW_BYTES = 680;

int main(int argc, char** argv) {
    if (argc != 7) { fprintf(stderr, "usage: replay MODEL OFFSET ACT FIRST_ROW ROWS STALL_SEED\n"); return 2; }
    const uint64_t offset = strtoull(argv[2], nullptr, 10);
    const uint32_t first = strtoul(argv[4], nullptr, 10), rows = strtoul(argv[5], nullptr, 10);
    uint32_t lfsr = strtoul(argv[6], nullptr, 10);
    int fd = open(argv[1], O_RDONLY);
    struct stat st;
    if (fd < 0 || fstat(fd, &st)) { perror("model"); return 1; }
    const uint8_t* model = (const uint8_t*)mmap(nullptr, st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    if (model == MAP_FAILED) { perror("mmap"); return 1; }
    const uint8_t* weights = model + offset + (uint64_t)first * ROW_BYTES;
    uint8_t act[688] = {0};
    FILE* f = fopen(argv[3], "rb");
    if (!f || fread(act, 1, 680, f) != 680) { fprintf(stderr, "activation read failed\n"); return 1; }
    fclose(f);

    const uint64_t weight_bytes = (uint64_t)rows * ROW_BYTES;
    const uint64_t beats = 43 + (weight_bytes + 15) / 16;
    Verilated::commandArgs(argc, argv);
    Vkv_q8_head_tile dut;
    auto tick = [&] { dut.clk = 0; dut.eval(); dut.clk = 1; dut.eval(); };
    dut.resetn = 0; dut.start = 0; dut.s_valid = 0;
    for (int i = 0; i < 4; ++i) tick();
    dut.resetn = 1; tick();
    dut.rows = rows; dut.row_base = first; dut.start = 1; tick(); dut.start = 0;

    uint64_t sent = 0, cycles = 0, stalled = 0;
    bool done = false;
    while (!done && cycles < beats * 8 + 100000) {
        bool offer = sent < beats;
        if (offer && lfsr) {
            lfsr = (lfsr << 1) | (((lfsr >> 31) ^ (lfsr >> 21) ^ (lfsr >> 1) ^ lfsr) & 1);
            if ((lfsr & 7) == 0) { offer = false; ++stalled; }
        }
        uint8_t beat[16] = {0};
        if (offer) {
            if (sent < 43) {
                memcpy(beat, act + sent * 16, 16);
            } else {
                uint64_t at = (sent - 43) * 16, n = weight_bytes - at < 16 ? weight_bytes - at : 16;
                memcpy(beat, weights + at, n);
            }
            memcpy(dut.s_data.data(), beat, 16);
        }
        dut.s_valid = offer;
        dut.clk = 0; dut.eval();
        const bool accepted = offer && dut.s_ready;
        dut.clk = 1; dut.eval();
        if (accepted) ++sent;
        ++cycles;
        done = dut.done;
    }
    if (!done) { fprintf(stderr, "timeout after %" PRIu64 " cycles, %" PRIu64 " beats\n", cycles, sent); return 1; }
    printf("{\"first_row\":%u,\"rows\":%u,\"cycles\":%" PRIu64 ",\"beats_offered\":%" PRIu64
           ",\"stalled_cycles\":%" PRIu64 ",\"beats_in\":%u,\"rows_done\":%u,\"flags\":%u,\"top_valid\":%u,"
           "\"checksum\":%" PRIu64 ",\"top\":[",
           first, rows, cycles, sent, stalled, dut.beats_in, dut.rows_done, dut.flags, dut.top_valid,
           (uint64_t)dut.checksum);
    for (int k = 0; k < 4; ++k) {
        uint64_t value;
        memcpy(&value, (const uint8_t*)dut.top_value.data() + 8 * k, 8);
        printf("%s[%" PRId64 ",%u]", k ? "," : "", (int64_t)value, dut.top_index[k]);
    }
    printf("]}\n");
    return 0;
}
