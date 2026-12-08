// Verilator test of gemma_head_u_lane (default) or, with -DPLAIN, the baseline
// gemma_head_lane on the original 680-byte rows. Writes one JSON object.
//   tb real HEAD.bin HIDDEN.bin POSITION FIRST_ROW ROWS [gaps]   real rows at line rate (or with gaps)
//   tb directed                                                  synthetic cases (U lane only)
#include "oracle.h"
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <string>
#include <vector>
#include "verilated.h"
#ifdef PLAIN
#include "Vgemma_head_lane.h"
typedef Vgemma_head_lane Dut;
static const int ROW = 680;
#else
#include "Vgemma_head_u_lane.h"
typedef Vgemma_head_u_lane Dut;
static const int ROW = 360;
#endif

struct Result { std::vector<uint32_t> ids, bits; long cycles = 0, first_weight_cycle = -1, weight_beats = 0; uint32_t best_id = 0, best_bits = 0; bool fault = false, transport = false, timeout = false; long rows_seen = 0; };

// One command: activation (680 B), then `sent` rows of ROW bytes; the lane is told `rows`.
static Result run(const uint8_t* act, const std::vector<uint8_t>& rows_bytes, int rows, uint32_t base, double gap, double stall, unsigned seed, long error_beat = -1) {
    std::vector<uint8_t> stream(43 * 16, 0);
    memcpy(stream.data(), act, 680);
    stream.insert(stream.end(), rows_bytes.begin(), rows_bytes.end());
    while (stream.size() % 16) stream.push_back(0);
    const long beats = stream.size() / 16, sent = rows_bytes.size() / ROW;
    std::mt19937 rng(seed); std::uniform_real_distribution<double> uni(0, 1);
    Dut* d = new Dut;
    Result r; long ptr = 0, cycle = 0, idle = 0;
    auto tick = [&](bool sample) {
        d->clk = 0; d->eval();
        bool accept = false, out = false;
        if (sample) {
            accept = d->beat_valid && d->beat_ready;
#ifdef PLAIN
            out = d->score_valid;
            if (out) { r.ids.push_back(d->score_id); r.bits.push_back(d->score_bits); }
#else
            out = d->u_valid && d->u_ready;
            if (out) { r.ids.push_back(d->u_id); r.bits.push_back(d->u_bits); }
#endif
        }
        d->clk = 1; d->eval();
        if (accept) { if (ptr >= 43) { if (r.first_weight_cycle < 0) r.first_weight_cycle = cycle; r.weight_beats++; } ptr++; }
        idle = (accept || out) ? 0 : idle + 1;
        ++cycle;
    };
    d->resetn = 0; d->start = 0; d->blocks = 20; d->act_beats = 43; d->rows = rows; d->base_id = base; d->beat_valid = 0;
#ifdef PLAIN
    d->rephase = 0; d->hidden_valid = 0; d->hidden_index = 0;
#else
    d->u_ready = 1; d->beat_error = 0;
#endif
    tick(false); tick(false); d->resetn = 1; d->start = 1; tick(false); d->start = 0; cycle = 0;
    while ((long)r.ids.size() < sent && idle < 2000) {
        const bool valid = ptr < beats && !(uni(rng) < gap);
        d->beat_valid = valid;
        for (int w = 0; w < 4; ++w) { uint32_t v = 0; if (ptr < beats) memcpy(&v, &stream[ptr * 16 + 4 * w], 4); d->beat_data[w] = v; }
#ifndef PLAIN
        d->u_ready = !(uni(rng) < stall);
        d->beat_error = ptr == error_beat;
#endif
        tick(true);
    }
    r.timeout = (long)r.ids.size() < sent;
    r.cycles = cycle;
    d->beat_valid = 0; for (int i = 0; i < 4; ++i) tick(false);
    r.best_id = d->best_id; r.best_bits = d->best_bits; r.fault = d->numeric_fault; r.rows_seen = d->rows_seen;
#ifndef PLAIN
    r.transport = d->transport_fault;
#endif
    delete d; return r;
}

static std::vector<uint8_t> read_file(const char* path, long offset, long size) {
    FILE* f = fopen(path, "rb"); if (!f) { fprintf(stderr, "cannot open %s\n", path); exit(2); }
    std::vector<uint8_t> v(size); fseek(f, offset, SEEK_SET); if ((long)fread(v.data(), 1, size, f) != size) { fprintf(stderr, "short read %s\n", path); exit(2); } fclose(f); return v;
}
static float as_float(uint32_t u) { float f; memcpy(&f, &u, 4); return f; }
// Compare a run with expected values; returns mismatches. Also checks ids, the best row (largest, lowest index) and no fault.
static long check(const Result& r, const std::vector<uint32_t>& expect, uint32_t base, long& best_bad) {
    long bad = r.ids.size() != expect.size();
    size_t best = 0;
    for (size_t i = 0; i < expect.size() && i < r.ids.size(); ++i) {
        bad += r.ids[i] != base + i || canonical(r.bits[i]) != canonical(expect[i]);
        if (as_float(expect[i]) > as_float(expect[best])) best = i;
    }
    best_bad = expect.empty() ? 0 : (r.best_id != base + best || canonical(r.best_bits) != canonical(expect[best]));
    return bad;
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    const std::string mode = argc > 1 ? argv[1] : "";
    if (mode == "real" && argc >= 7) {
        const int position = atoi(argv[4]); const long first = atol(argv[5]), rows = atol(argv[6]); const double gap = argc > 7 ? atof(argv[7]) : 0;
        std::vector<uint8_t> head = read_file(argv[2], first * 680, rows * 680), hid = read_file(argv[3], (long)position * 2560, 2560);
        uint8_t act[680]; quantize_activation((const float*)hid.data(), act);
        std::vector<uint8_t> bytes((size_t)rows * ROW); std::vector<uint32_t> expect(rows); long bound_bad = 0; double width = 0;
        for (long i = 0; i < rows; ++i) {
            const float f = oracle_f(&head[i * 680], act);
            uint8_t h[360]; to_high_plane(&head[i * 680], h); const float u = oracle_u(h, act);
            bound_bad += !(u >= f); width += (double)u - f;
#ifdef PLAIN
            memcpy(&bytes[i * ROW], &head[i * 680], 680); expect[i] = bits_of(f);
#else
            memcpy(&bytes[i * ROW], h, 360); expect[i] = bits_of(u);
#endif
        }
        Result r = run(act, bytes, (int)rows, (uint32_t)first, gap, gap, 1);
        long best_bad; const long bad = check(r, expect, (uint32_t)first, best_bad);
        printf("{\"case\":\"real\",\"lane\":\"%s\",\"position\":%d,\"first_row\":%ld,\"rows\":%ld,\"gap\":%.2f,\"mismatches\":%ld,\"best_mismatch\":%ld,\"fault\":%d,\"timeout\":%d,"
               "\"best_id\":%u,\"best_bits\":\"%08x\",\"oracle_u_below_f\":%ld,\"mean_u_minus_f\":%.4f,\"cycles\":%ld,\"first_weight_cycle\":%ld,\"weight_beats\":%ld,\"clocks_per_row\":%.4f}\n",
#ifdef PLAIN
               "plain",
#else
               "u",
#endif
               position, first, rows, gap, bad, best_bad, r.fault, r.timeout, r.best_id, r.best_bits, bound_bad, width / rows, r.cycles, r.first_weight_cycle, r.weight_beats,
               (double)(r.cycles - r.first_weight_cycle) / rows);
        return bad || best_bad || r.fault || r.timeout || bound_bad;
    }
#ifndef PLAIN
    if (mode == "directed") {
        std::mt19937 rng(20261208); long failures = 0; bool first = true;
        printf("{\"case\":\"directed\",\"results\":[");
        auto emit = [&](const char* name, long rows, long bad, long best_bad, const Result& r, bool expect_fault, bool expect_transport, const char* note) {
            const bool ok = !r.timeout && r.fault == expect_fault && r.transport == expect_transport && (expect_fault || (bad == 0 && best_bad == 0));
            failures += !ok;
            printf("%s{\"name\":\"%s\",\"rows\":%ld,\"mismatches\":%ld,\"best_mismatch\":%ld,\"fault\":%d,\"expected_fault\":%d,\"transport_fault\":%d,\"best_id\":%u,\"pass\":%s,\"note\":\"%s\"}",
                   first ? "" : ",", name, rows, bad, best_bad, r.fault, expect_fault, r.transport, r.best_id, ok ? "true" : "false", note);
            first = false;
        };
        auto half_scale = [&](bool allow_negative) { uint16_t h = (uint16_t)(((rng() % 30) + 1) << 10 | (rng() & 1023)); if (allow_negative && (rng() & 3) == 0) h |= 0x8000; return h; };
        auto make_act = [&](uint8_t* act, int kind) {       // 0 random, 1 all -127, 2 all +127, 3 all zero, 4 random with negative scales
            for (int b = 0; b < 20; ++b) {
                uint16_t s = half_scale(kind == 4); if (kind == 3 && (b & 1)) s = 0; memcpy(act + 34 * b, &s, 2);
                for (int i = 0; i < 32; ++i) act[34 * b + 2 + i] = (uint8_t)(int8_t)(kind == 1 ? -127 : kind == 2 ? 127 : kind == 3 ? 0 : (int)(rng() % 255) - 127);
            }
        };
        auto make_rows = [&](std::vector<uint8_t>& rows, long n, int kind) {   // 0 random, 1 all -8, 2 all 7, 3 alternating -8/7
            rows.resize(n * 360);
            for (long r = 0; r < n; ++r) for (int b = 0; b < 20; ++b) {
                uint16_t s = half_scale(true); memcpy(&rows[r * 360 + 18 * b], &s, 2);
                for (int j = 0; j < 16; ++j) rows[r * 360 + 18 * b + 2 + j] = kind == 1 ? 0x88 : kind == 2 ? 0x77 : kind == 3 ? 0x78 : (uint8_t)rng();
            }
        };
        auto expected = [&](const std::vector<uint8_t>& rows, const uint8_t* act) { std::vector<uint32_t> e(rows.size() / 360); for (size_t i = 0; i < e.size(); ++i) e[i] = bits_of(oracle_u(&rows[i * 360], act)); return e; };
        auto simple = [&](const char* name, int act_kind, int row_kind, long n, double gap, double stall, const char* note) {
            uint8_t act[680]; std::vector<uint8_t> rows; make_act(act, act_kind); make_rows(rows, n, row_kind);
            Result r = run(act, rows, (int)n, 1000, gap, stall, 7); long bb; const long bad = check(r, expected(rows, act), 1000, bb);
            emit(name, n, bad, bb, r, false, false, note);
        };
        {   // Reach the positive 18-bit and 19-bit signed destinations at their critical boundary.
            uint8_t act[680]; std::vector<uint8_t> rows(2*360,0x88);
            for (unsigned b=0;b<20;++b) {
                act[b*34]=255; act[b*34+1]=0x7b;
                std::fill_n(act+b*34+2,32,uint8_t(0x80));
                for (unsigned row=0;row<2;++row) {
                    rows[row*360+b*18]=255; rows[row*360+b*18+1]=0x7b;
                }
            }
            Result r=run(act,rows,2,1000,0.2,0.3,19);
            long best_bad;
            const long bad=check(r,std::vector<uint32_t>(2,0x5b1fd801),1000,best_bad);
            emit("full_int8_max_finite_row",2,bad,best_bad,r,false,false,
                 "eight (-128)*(-128) products per lane, both scales 65504, two tied rows");
        }
        simple("random", 0, 0, 4000, 0, 0, "random nibbles, activations and scales of both signs in the weights");
        simple("negative_activation_scale", 4, 0, 2000, 0, 0, "activation block scales of both signs: the XOR of U-4");
        simple("nibbles_all_minus8_x_minus127", 1, 1, 64, 0, 0, "signed extremes");
        simple("nibbles_all_plus7_x_plus127", 2, 2, 64, 0, 0, "signed extremes");
        simple("nibbles_alternate_x_minus127", 1, 3, 64, 0, 0, "signed extremes");
        simple("nibbles_alternate_x_plus127", 2, 3, 64, 0, 0, "signed extremes");
        simple("zero_activation_equal_bounds", 3, 0, 64, 0, 0, "x = 0 everywhere: U = L = F = 0 for all rows, best is row 0");
        simple("backpressure_input", 0, 0, 2000, 0.4, 0, "random beat_valid gaps");
        simple("backpressure_output", 0, 0, 2000, 0, 0.5, "random u_ready stalls");
        simple("backpressure_both", 4, 0, 2000, 0.3, 0.3, "gaps and stalls together");
        {   // ties: the largest row appears three times; the lowest index must win
            uint8_t act[680]; std::vector<uint8_t> rows; make_act(act, 0); make_rows(rows, 40, 0);
            std::vector<uint32_t> e = expected(rows, act); size_t top = 0; for (size_t i = 1; i < e.size(); ++i) if (as_float(e[i]) > as_float(e[top])) top = i;
            std::vector<uint8_t> t(rows.begin() + top * 360, rows.begin() + top * 360 + 360);
            for (int at : {3, 17, 31}) std::copy(t.begin(), t.end(), rows.begin() + at * 360);
            Result r = run(act, rows, 40, 500, 0, 0, 3); long bb; const long bad = check(r, expected(rows, act), 500, bb);
            const bool lowest = r.best_id == 500 + std::min<size_t>(top, 3);
            emit("ties_lowest_index", 40, bad + !lowest, bb, r, false, false, "the largest U occurs at several rows");
        }
        {   // non-finite: weight scale Inf, weight scale NaN, activation scale Inf, one row too many
            for (int k = 0; k < 4; ++k) {
                uint8_t act[680]; std::vector<uint8_t> rows; make_act(act, 0); make_rows(rows, 32, 0); int told = 32;
                if (k == 0) { uint16_t s = 0x7c00; memcpy(&rows[20 * 360 + 18 * 7], &s, 2); }
                if (k == 1) { uint16_t s = 0xfe01; memcpy(&rows[5 * 360 + 18 * 19], &s, 2); }
                if (k == 2) { uint16_t s = 0x7c00; memcpy(act + 34 * 11, &s, 2); }
                if (k == 3) told = 31;
                Result r = run(act, rows, told, 0, 0, 0, 5);
                static const char* names[] = {"weight_scale_inf", "weight_scale_nan", "activation_scale_inf", "row_beyond_count"};
                emit(names[k], 32, 0, 0, r, true, false, "numeric_fault must be set");
            }
        }
        {   // read error on one accepted weight beat
            uint8_t act[680]; std::vector<uint8_t> rows; make_act(act, 0); make_rows(rows, 32, 0);
            Result r = run(act, rows, 32, 0, 0.2, 0.2, 9, 43 + 200); long bb; const long bad = check(r, expected(rows, act), 0, bb);
            emit("beat_error_sets_transport_fault", 32, bad, bb, r, false, true, "values unaffected, transport_fault sticky");
        }
        printf("],\"failures\":%ld}\n", failures);
        return failures != 0;
    }
#endif
    fprintf(stderr, "usage: tb real HEAD.bin HIDDEN.bin POSITION FIRST_ROW ROWS [gap] | tb directed\n"); return 2;
}
