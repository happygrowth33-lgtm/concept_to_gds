# Two-position shared-weight prefill projection slice

| Requirement | Contract |
| --- | --- |
| P1 Numerical oracle | For rows 0–15 of blk.0.ffn_gate.weight and consecutive teacher-known prompt positions 0 and 1, reproduce every binary32 bit from the A53 native projection. The 640 inputs comprise 20 ordered 34-byte Q8_0 blocks. Use one unchanged gemma_q8_exact. Do not change scale conversion, parity accumulators or balanced reduction. |
| P2 Matched control | Compare a single-position run repeated for two tokens with a two-position run. Both use the same engine, four-row weight group, 128-bit ready/valid input, 128-bit packed four-row output, read timing, backpressure and reset. Use a four-row common weight buffer so rows are contiguous, no row incurs artificial padding, and each output beat targets contiguous words. |
| P3 Traffic | Each activation is a private prepacked 680-byte vector padded to 688 bytes, fetched once per position on the same ingress as weights. Each weight group is 2,720 bytes, fetched for each position in the control and once for the pair. Count accepted input beats by address class, issued reads, on-chip accesses, delivered output beats, cycles from initial request through final output, local payload storage and transient buffering. Price startup once per at-most-16-beat physical read burst; split on 4 KiB. Output timing ends on accepted payload. No AXI control/B round-trip or system timing claim. |
| P4 Handshakes | The RTL emits a stable address and beat count while a read request stalls, accepts bytes only on input handshake, masks activation tail padding, holds all result fields through output stalls, and advances the group only after delivery. Synchronous active-high reset drops local work. No architectural write, KV append, sampler, retirement or token-dependent speculation is part of this projection. |
| P5 Falsification | Check all 32 float words in each configuration against external native data. Verify the complete schedule of request addresses, output addresses and accepted beat counts. Exercise a withheld final activation/weight beat, output stalls and subsequent resumption. Require exact results and conservation. Corrupt one weight or swap the captured position oracle and require rejection. |
| P6 Physical scope | Map both standalone configurations identically with Yosys XCUP if economical. No FPGA synthesis/route, no system or board run. A measured slice ratio confers no model-wide speed or timing guarantee. |

The alternatives are two complete projection lanes that consume a shared weight block concurrently, and one lane that replays a four-row buffer for each position. This experiment chooses one lane to isolate weight-byte savings from added floating-point compute. It serializes fetch, local compute and delivery and measures that policy for both configurations. B=2 retains both activation vectors and reuses the weight cache; B=1 reuses one activation slot throughout the 16 rows and then replaces it for the next position. Group-major tagged result order for B=2 is private to the scratch interface. Numeric block order, row order per position and final position-major addresses are identical. These tests assume two pre-existing valid activations for the same prompt/layer. No activation generation or inter-layer scheduling is implied.

## Measured results

Both variants delivered the same 32 binary32 words as the raw A53 capture. The complete 6,314,504-byte callback stream, node listing and prompt receipt were hash-verified independently. Graph 0 node 36 identifies a 640 × 2,048 Q8_0 FFN gate projection. The native job has six prompt positions. The slice reads only positions 0 and 1 (ids 2 and 818), rows 0–15. The generator checks the full 1,392,640-byte matrix digest before selecting 10,880 weight bytes. Simulation and mapping use the complete real arithmetic lane. The separate protocol proof abstracts that lane.

| Per two positions, same 16 rows | Serial B=1 | Shared B=2 |
| --- | ---: | ---: |
| Weight ingress, 16-byte beats / bytes | 1,360 / 21,760 | 680 / 10,880 |
| Activation ingress, 16-byte beats / bytes | 86 / 1,376 | 86 / 1,376 |
| Delivered result beats / bytes | 8 / 128 | 8 / 128 |
| Logical requests / modeled physical read bursts | 10 / 98 | 6 / 52 |
| Activation / weight cache capacity in useful bytes | 680 / 2,720 | 1,360 / 2,720 |
| Activation / weight cache fills, 34-byte blocks | 40 / 640 | 40 / 320 |
| Internal activation / weight cache reads, 34-byte blocks | 640 / 640 | 640 / 640 |
| Nominal read / compute / output service cycles | 2,044 / 928 / 40 | 1,084 / 928 / 40 |
| Nominal elapsed cycles | 3,012 | 2,052 |
| Stalled read / compute / output service cycles | 2,629 / 928 / 320 | 1,418 / 928 / 320 |
| Stalled elapsed cycles | 3,877 | 2,666 |
| Matched XCUP LUT1–LUT6 / FF / DSP48E2 / RAMB36E2 | 8,062 / 1,896 / 43 / 8 | 8,169 / 1,896 / 43 / 8 |

The useful activation payload totals 1,360 bytes in each case. Each 680-byte record has eight bytes of transport padding. The RTL consumes at most one 16-byte input beat per clock, assembled across 34-byte block boundaries. The single ingress alternates between activation preload and weight fetch. There are no dedicated activation ingress ports. Both variants also have two 16-byte history registers, two 34-byte synchronous cache output registers, and one 16-byte output register before the sink, in addition to common lane/control state. The extra 680 useful activation bytes fit within the same RAMB36E2 primitive count on this mapping; the paired implementation adds 107 raw logic LUTs. An integrated port or different RAM packing can change this area cost.

The measurement starts at the first read-request opportunity after reset and ends on the final accepted 16-byte result beat. One clock accepts each logical read request. The responder subdivides each packed range at 16 beats and at 4 KiB, inserting six idle clocks before each burst. Nominal output stalls four clocks per beat. The stressed responder additionally withholds each final input beat for 31 clocks, injects periodic input gaps, stalls each read request for five clocks and stalls each output for 39 clocks. It completes with unchanged ordered addresses, numerics and accepted payload counts. The address/beat interface is a slice test transport. There is no AXI AW/W/B or AR response protocol implementation in these timings.

The actual single-lane front ends fetch each four-row group, compute, and deliver output in separate phases. This removes 960 nominal cycles (31.9%) here. The resident design can fetch from four readers while computing. For the same single-lane work and independent read, compute and output resources, perfect overlap gives the lower bound max(read service, compute service, output service). The nominal floors are 2,044 and 1,084 cycles. Those are independent floors and their ratio is not an observed speedup. For example, with negligible burst overhead and effective read bandwidth of one 16-byte beat per clock, the floors become max(1,446, 928, 8) and max(766, 928, 8). If effective read service reaches 1,446 / 928 = 1.56 beats per clock across readers and startup is hidden, either variant can be compute-limited at 928 cycles for this single-lane workload. An actual four-reader, multi-lane design has different resource service rates. Only exposed weight fetch time can yield a cycle saving there. These measurements exclude other projections, activation generation, attention/KV dependencies, system fabric effects and host delivery.

Both modes rejected a corrupted real weight byte and a swapped-position A53 oracle. Negative receipts contain comparison digests and the first rejected position/group. A depth-5 k-induction proof for each parameter checks stall stability of result and read requests, preservation of assembly counters when input is absent, and row block range. The abstract lane may stall arbitrarily and supply any result; only initial reset is assumed. Count, numeric equality and liveness with responsive endpoints are per-fixture simulation results. No physical timing, DDR or board measurement is included.

## Replay

Run from this design directory. Supply a fresh absolute build path. The original capture directory must also contain the matching short.nodes.tsv and short.result.json. The native captured activation, weights, expected FP32 payloads and generated hex inputs are private and absent from the public receipts.

```sh
python3 tb/check.py sim /absolute/build --capture /path/to/short.proj.bin --arena /path/to/projections.bin
python3 model.py /absolute/build/simulation.json
python3 tb/check.py area /absolute/map-build
cd formal
sby -d /absolute/formal-serial protocol.sby serial
sby -d /absolute/formal-pair protocol.sby pair
```

For a source-independent recheck of the archived measurements, run `python3 model.py evidence/simulation.json`. Area numbers are matched flattened Yosys XCUP standalone mappings without I/O pads. Source and input digests are in the compact JSON receipts. The clocks represent simulation cycles only.
