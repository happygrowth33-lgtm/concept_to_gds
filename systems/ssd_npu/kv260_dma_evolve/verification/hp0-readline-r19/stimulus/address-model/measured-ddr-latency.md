# Integrated AXI timing experiment

R19-T1. On each of four independent HP lanes an AR sampled at edge t may present its first R at edge t+Lr. A write response may first be presented at max(AW handshake edge, WLAST handshake edge)+Lw. Lr and Lw are total edge distances, each at least one. Nominal is 1/1. The sensitivity point is 24/12 cycles at an assumed 125 MHz (192/96 ns). This is a deterministic simulation assumption. Normal mode adds no imposed READY or response-valid stalls. The existing stalls mode applies its deterministic gates in addition to these lower bounds.

R19-T2. Reads and writes are ordered independently per port. A pending first response may wait behind an older burst or a held response. Subsequent R beats and eligible B responses can transfer every cycle. Valid payload remains stable under backpressure. Every burst is aligned, 128-bit INCR, contained in one 4 KiB page and one declared arena. Independently accepted AW and W, including early WLAST, contribute exactly one B per write.

R19-T3. Reuse the baseline integrated M4 revision 29b79f25c8cfccabf56875ad9622e35e278cac34, exact seven-position fixture, normal arbitration, striped provider and native A53 capture. Check every retirement and per-port handshake, raw FFN bytes, both token IDs and native capture. Preserve the historical full.csv schema and dumps; put instrumentation in sidecars. Compare decode position 6 separately from prompt positions 0..5. Compare a nominal replay to the archived 1/1 trace byte for byte. No physical or throughput qualification is implied.

R19-T4. Record AR/R/AW/W/B handshakes, WSTRB-qualified write bytes, physical 16-byte read beats, per-channel VALID without READY cycles, outstanding peak, first-R and B handshake latency, and idle edges between accepted beats within a read burst. Group by command and HP to distinguish local ops from projection (6) and head-family (14,16,17). Preserve the position-6 local HP0 AR/AW trace and retirement markers for independent line analysis. Cycles exclude reset. The existing command retirement counts remain the authority for physical bytes, descriptor fields for logical bytes.

## Running and reading the evidence

Append `24 12` to the usual seven arguments of `ffn_system.sh`. Omit both latency arguments or pass `1 1` for the nominal control. Run each new system revision and setting in a fresh absolute output directory. The shell launcher uses its own version of the observation wrapper and C++ harness and materializes the RTL at its revision argument. Keep the shell launcher's Git revision as well as the RTL revision.

To run the directed C++ checks using a completed Verilator build, set OBJ to the absolute Verilator object directory, TB to the absolute path to this directory, OUT to a new result directory, and FIXTURE to the system fixture. The linker flags below are for the macOS toolchain used in this experiment.

```sh
inc="$(verilator -getenv VERILATOR_ROOT)/include"
c++ -std=c++17 -O2 -I"$OBJ" -I"$inc" -I"$inc/vltstd" "$TB/ddr_port_test.cpp" \
    "$OBJ/verilated.o" "$OBJ/verilated_threads.o" "$OBJ/Vobserved_decoder__ALL.a" \
    -Wl,-U,__Z15vl_time_stamp64v,-U,__Z13sc_time_stampv -pthread -o "$OUT/ddr_port_test"
"$OUT/ddr_port_test" "$FIXTURE/arenas.tsv"
python3 "$TB/ddr_score.py" "$CAMPAIGN" "$OUT" 24 12 >"$OUT/receipt.json"
```

The score pins the frozen M4 verifier, workload, input arenas and A53 captures. Use `--require-nominal-alias` when replaying the original M4 at 1/1. Every local logical read is checked against the initialized DDR contents at the accepted demand address, including cache hits. Only an aligned HP0 local 16-beat fill covering that same pending demand may return initialized-or-poison bytes on its non-demand beats. Every burst still must fit within one declared arena and a 4 KiB page. Writes must match the sampled 16-byte logical payload in memory when acknowledged. Full-chip DDR token, FFN and retirement evidence use the unmodified trace format.

The sidecars are per command. In `axi.csv`, AR/R/AW/W/B count actual transfers, wbytes counts accepted WSTRB bits, peaks count outstanding transactions immediately after each clock edge, and the five stall columns count VALID with READY low. First and B latencies are handshake-to-handshake with queued or stalled responses included. Intraburst idle counts missing transfer edges between two accepted beats of the same burst. Minima and maxima are zero when the sample count is zero. `logical.csv` compares local read/write demand beats to physical read beats and AR handshakes. In `decode-local.csv`, lowercase r/w are logical handshakes and uppercase R/W are physical AR/AW handshakes. T marks retirement. Addresses are decimal. Each row belongs to decode position six. All scoring excludes MMIO/setup overhead from summed command times and includes it in whole-request cycles.

The score also reconstructs each MMIO token-call interval. The scheduler inserts FETCH and ISSUE edges between commands, and the host polls every 1,026 clocks, reading the returned token only on positions five and six. These per-position values are reconstructed from observed command durations. Their sum plus the 1,072-edge start sequence must equal the independently observed whole-request clock. The original nominal M4 and archived stalled FFN4 replay reproduce 29,590,016 and 35,884,526 clocks respectively. This reconstruction describes the simulated host routine.

Each port permits at most 64 outstanding read descriptors and 64 unmatched write-address descriptors and buffers up to 512 unmatched write beats. Completed, ordered B responses queue independently. There is one 128-bit R and one 128-bit W transfer opportunity per port per clock. No shared bandwidth cap, DRAM bank conflict, refresh, inter-port arbitration or physical interconnect delay is modeled. The 24/12 point is a first-response sensitivity setting with a fully pipelined data channel. No board-specific DDR latency calibration was supplied.

For two complete decode traces at the same latency, run `python3 ddr_lines.py BASE/decode-local.csv CANDIDATE/decode-local.csv FIXTURE/arenas.tsv`. It checks every logical command byte count against expected.tsv and predicts the complete baseline and candidate physical AR/AW address/length sequence. The candidate invalidates matching cached lines on local writes and flushes both on command retirement. A conservative alternative flushes both on every write. Net extra read beats subtract logical demand beats from physical transfers. Never-demanded fill beats count each fetched word that was never returned before invalidation or replacement, even when other words in the same fill were demanded repeatedly.

## Measured R19 results

These are Verilator clocks on the seven-position native fixture. The first three timing columns sum measured command issue-to-retirement clocks. The whole request uses the observed final simulator clock and includes MMIO and scheduler overhead.

| RTL | First R / B | Prefill 0–5 | Decode 6 | Decode local | Whole request |
| --- | --- | ---: | ---: | ---: | ---: |
| M4 | 1/1 | 23,065,354 | 6,512,350 | 1,466,820 | 29,590,016 |
| M4 | 24/12 | 37,425,668 | 8,991,373 | 3,932,106 | 46,429,754 |
| M4 + HP0 read lines | 1/1 | 22,630,225 | 6,439,445 | 1,393,915 | 29,081,120 |
| M4 + HP0 read lines | 24/12 | 26,226,668 | 7,041,324 | 1,982,057 | 33,280,538 |

- R19-T1/T2 passed 64 back-to-back independent read and write transactions. In the no-backpressure fixture each first-R/B handshake occurred at the exact configured distance (1/1 and 24/12 respectively), and all remaining replies arrived one per clock. The seeded 128-transaction scoreboard exercised all five stalled channels. The guard tests rejected page crossings, undeclared addresses, wrong fill placement and uninitialized demand reads.
- R19-T3 passed all 3,801 retirements, 30 watched results, 126 FFN byte-dump pairs, 121 native-comparable A53 cases and the delivered IDs 9079 and 236761 in every case. Native input was unavailable at layer 17 for prompt positions 0–4. The nominal M4 full trace was byte-identical to its archived run, SHA-256 `fc5057842883a687b62cc373a55b5210863904e39fee6d160f8c6738fd21c717`. M4 had the same ordered non-timing trace under both memory profiles. All four FFN inputs and outputs had SHA-256 `75b9588aaa64c993fe6f1598c61c05bd4af09cd262edb41feeecd9cfd7b01571` and `5ed2dded4c6476942ac56817f7e3358358dd5778757af309a9cfb3e38e1279e9` respectively.
- R19-T4 measured 88,235 local read demands (1,411,760 bytes) and 42,463 local write beats (679,408 bytes) in decode position six. The original transport issued one AR per demand. The read-line candidate issued 5,695 ARs and received 91,120 physical beats. Of these, 2,885 beats (46,160 bytes) were never used; 82,540 demands hit a resident line. The independent selective-invalidation model matched all 48,158 ordered candidate AR/AW addresses and lengths, starting from the original M4 demand stream. An alternate flush on every local write predicted 8,553 read bursts and 48,613 unused beats.
- Original M4 local decode gained 2,465,286 clocks of delay under 24/12. Adding all transaction delays without overlap would predict 2,496,498. No such additive estimate is used in the table. The read-line candidate saved 1,950,049 measured decode clocks under 24/12; the other decoder engines had identical measured totals between the two RTL variants at each matched latency.

The control RTL revision is `29b79f25c8cfccabf56875ad9622e35e278cac34`, the candidate RTL is `692b0fa99a6774530a119c5d3be207e87f4090b2`, and the shared compiled harness is `56f89930e21d8774bc631e42aaf0ee0d990fefc2`. Evidence is under `build/kv260-gemma-dma-evolve/ddr-latency-r19-run` and sibling `hp0-readline-r19-run`. Each per-setting directory contains a native and per-port receipt. Both independent address predictions are in the control's per-setting `lines.json`. The control comparison SHA-256 is `9e64d8c8ca3005ddf4fc058e6f48ac4e6f48cc21a8cf7f68d80d8dbf1a0084e8`. This experiment qualifies the simulated response behavior and short workload. Board latency, routed timing and deployed token delivery require separate evidence.
