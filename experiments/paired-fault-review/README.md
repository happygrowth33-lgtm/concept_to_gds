# Independent paired-head fault replay

The paired endpoint at `4534987ad578ca9f0c6930bd65a8898b5a5918aa` passed all 32 directed cases. Its pre-fix parent under test, `fa3ae90de66a256cd6f91bc8ce305a5498cf5ce7`, passed 9 and failed 23. Both used the same bench, four real AXI readers, paired dot lanes, GEGLU bridges and two body writers. The sole RTL inputs with different SHA-256s are gemma_paired_head.sv and kv_hp_reader.v.

| Case | Pre-fix endpoint | Fixed endpoint |
| --- | --- | --- |
| Natural SLVERR on weight port 0 | 243 peer beats in 17 bursts at injection. Issued 493 more read addresses. Retired at clock 3,785. | Same outstanding workload. Drained 370 more R handshakes, issued zero more ARs and retired at 422. |
| SLVERR with indefinitely blocked lane input | Both runs first accumulated 37 cycles with buffered valid data and zero effective readiness. At injection there were 285 peer beats in 21 bursts. The pre-fix endpoint continued offering input to its blocked lanes for 54,846 cycles and had no retirement by 55,000. | Effective ready was zero for 390 clocks. There were zero arithmetic input offers after the error. The delayed port-3 RLAST arrived at 383, while other accepted bursts continued to drain. The endpoint accepted 395 R beats after the error, issued zero new ARs, and retired at 490 with no writes. |
| Existing AR held across SLVERR | A stable stalled AR survived, then additional work issued. | Exactly one existing stalled AR completed at 210. Its address and length remained stable. Retired at 422 after the delayed read responses. |
| Error on last B of destination 0 | Actual successful final B mask was 00. Endpoint returned success 01, fault 11. | Returned success 00, fault 11. Destination 1 issued zero AWs. |
| Error on last B of destination 1 | Actual successful final B mask was 01. Endpoint returned success 11, fault 11. | Returned success 01, fault 10. Destination 0's final B occurred at 4,001, destination 1's failed B at 4,421, retirement at 4,423. |
| 20 invalid descriptors | Bad shape and unaligned first activation rejected before DMA. The remaining 18 issued a real activation AR. The bench stops each unsafe command on the first accepted AR. | All 20 immediately returned fault 11 with zero AR, R, AW, W or B handshakes. |
| Seven legal controls | All seven passed. | Identical per-case traffic, result data, counters, retirement clock and tags. Includes all four supported shapes, exact DDR_LOW upper end, abutting destinations and aliased read-only activations. |

Clock numbers count rising edges from the bench's reset sequence. Source-row and range controls use real AXI activity and split bursts across 4KiB boundaries. Inputs and weights contain well-formed zeros. These runs check the complete output extent and zero words, DMA byte ledgers and tagged retirement. The tables measure endpoint transactions only. Arithmetic correctness for general activations, external arena allocation, reset during live transactions, malformed RLAST recovery, whole-session publication and board timing are outside this experiment.

## What the lane clamp establishes

The named clamp case uses a test-only hierarchical force on the four compute-consumer ready bits to hold them at zero. All reads, queues and responses remain real. The bench directly observes effective ready and `beat_valid` at the arithmetic lane instance. It distinguishes a reader holding buffered data from the endpoint offering a beat to a lane. Data can disappear from the reader's stream during cancellation even though the forced compute readiness stays at zero. A separate case exercises natural lane flow, and the legal controls record natural stalls.

The original post-fix table scored 31/32. The fixed endpoint canceled early enough to produce only four simultaneous stream-valid/blocked cycles before retirement, below the preset ten-cycle coverage requirement. Its fault outcome was correct. The final bench delays the error until it has observed at least 36 valid/blocked cycles, keeps the original ten-cycle coverage check, and also checks the effective readiness and absence of post-error arithmetic offers. Both frozen revisions received this same stimulus change. The original result, events and exact bench restoration patch are in `evidence/original/`.

## Reproduction

Use `python3 verify.py` here to check all package hashes, cases, event witnesses, issued bursts and masks. Adding `--git /path/to/repo` verifies all 25 original RTL, include and ROM input digests against both pinned Git revisions. Each CSV records the first failed condition, the actual queue/beat counts and observed masks. The TSV files log selected raw handshake events, including every burst outstanding at injection, subsequent ARs, delayed RLAST, final B and retirement. They omit routine per-beat waveform data.

For a full rerun, use two existing clean checkouts at the SHAs above and two separate new absolute build paths. Verilator 5.046 and a C++17 compiler were used.

```sh
./build.sh "$PRE_CHECKOUT" "$NEW_PRE_BUILD"
(cd "$NEW_PRE_BUILD" && ./obj/Vprobe > cases.csv)
./build.sh "$POST_CHECKOUT" "$NEW_POST_BUILD"
(cd "$NEW_POST_BUILD" && ./obj/Vprobe > cases.csv)
```

The pre-fix negative control exits 1 and the fixed control exits 0. Each binary writes events.tsv in its working directory. The same epoch 9 covers absolute positions 510 and 511. The bench asserts stable retirement while the receiver withholds ready for 12 clocks. Reset is only used before command admission and the simulated slave eventually returns every accepted burst and delayed B.
