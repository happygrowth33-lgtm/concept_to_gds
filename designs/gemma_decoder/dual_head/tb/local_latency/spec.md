# Scalar and dual HP0 local transaction latency

Use the released READ_LINES=1 gemma_tensor_axi with its actual 128-bit AXI interface. The dual path goes through HAS_SLOW=1 gemma_hp_lane_cdc and its five gemma_clock_fifo instances, with the slow client owning HP0 throughout. The scalar control wires its AXI directly to the responder.

R41-1 selects all ordered demand reads/writes and all recorded AR/AW transactions for the first complete command of each local opcode present in position 6 of the frozen short16 img03 trace. Flush the local lines at command boundaries as the decoder does. Use deterministic, address-dependent synthetic payloads, verify every accepted write and returned beat, and compare every demand reply against an independent memory model. Raw address/length, AXI order, byte strobes and RLAST/WLAST must match the recorded geometry.

R41-2 keeps the system clock at 8 ns. Run a synchronous 8 ns HP0 control and a 5 ns HP0 at four relative first-edge offsets (0, 1, 731 and 2499 ps). Each accepted AR makes first R eligible for transfer 192 ns later. Each pair of accepted AW and final W makes B eligible 96 ns after the later acceptance. Use the first eligible sampling edge. Sustain consecutive R transfer opportunities, hold valid under backpressure and accept AW/W independently. No host stalls or local response throttling.

R41-3 pairs each demand by sequence against the control. Record endpoints from demand acceptance to response acceptance, request crossing, physical response, first and last beat at both interfaces and all return stalls. Compare measured system-cycle increments with the proposed 5–6 cycle charge for each physical transaction. The trace lacks original issue timestamps and payload bytes. This measures a bounded bus/transport experiment and cannot establish full-request runtime or physical frequency.

## Measured result

| Local demand, accepted to response accepted | Count per run | Scalar 8 ns | Dual 5 ns HP0 | Added 8 ns clocks |
|---|---:|---:|---:|---:|
| Read-line hit | 1,898 | 1 | 1 | 0 |
| 16-beat line fill | 129 | 41 | 47 | 6 |
| Single-beat write | 1,131 | 14 | 20 or 21 | 6 or 7 |

Every tested noncoincident phase, including the −1 ps and +1 ps controls, took 20 clocks for every write. At exact coincidence, 873 writes took 20 clocks and 258 took 21. Driving both clocks through nonblocking assignments produced byte-identical event timestamps to the blocking-generator run at zero phase. Simultaneous ideal RTL rising edges sample pre-edge registered Gray pointers. The ±1 ps perturbations establish simulator edge ordering. Physical setup/hold aperture, skew, phase drift and metastability are outside the experiment. The source test reissues the next demand as soon as the transport is ready, so its zero-phase frequency of 21-clock writes cannot be transferred to the original operator schedule.

| Observed interval over dual phases | 16-beat fill | Single-beat write |
|---|---:|---:|
| Demand acceptance to slow AR or paired AW/W | 8 ns | 8 ns |
| Slow AR or paired AW/W to external acceptance | 15.001–20 ns | 15.001–20 ns |
| External acceptance to first accepted R or B | 195 ns | 100 ns |
| First to last external accepted R | 85–90 ns | — |
| First external R or B to first slow acceptance | 25–29.999 ns | 24.001–32 ns |
| First to last slow accepted R | 120 ns | — |
| Last slow R or B to local response acceptance | 8 ns | 8 ns |

The 192/96 ns absolute minima align to the 8 ns scalar edges. The first eligible 5 ns sampling edges are 195/100 ns. The elapsed differences include both this quantization and request/response CDC. The read FIFO deasserted its HP-side ready for two or three 5 ns edges on every fill. Once the local tensor accepted its first R beat, all remaining 15 arrived on consecutive 8 ns clocks, just as in the scalar control. External backpressure therefore did not insert a local interbeat gap in these 16-beat fills. All seven simulations had the same ordered physical AR/AW/R/W/B payload stream, including all 2,064 R and 1,131 W payloads. Each 128-bit W had all byte strobes enabled. The corruption control changed the first requested read word by one bit and failed at demand 0. [Per-phase histograms, first and last beat samples and digests](result.json)

The original short16 scalar AXI trace contains 125,504 local fills and 890,708 local writes. Applying six clocks to every fill and six or seven to every write gives a **conditional 48.778–55.904 ms** across that request. Applying the previously proposed five to six clocks uniformly gave 40.648–48.778 ms. The phase counts observed here establish a range for the tested stimuli. A complete instruction stream can issue at different phases or with different AXI service. No full-system dual replay or physical timing enters either extrapolation. [Original 21-position AXI evidence](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/c9e44e1f978a7596c35abc9ca2a3c600aed4aaa8/designs/gemma_decoder/tb/ffn4/evidence/short16-lines1-24-12)

## Implication for HP0 placement and coalescing

The next bounded comparison should test a write-coalescing contract that retains correct read-after-write forwarding, first-error behavior and publication only after B responses drain. Writes account for 890,708 of 1,016,212 original local bus transactions. The R25 v2 shim, when required to return each real B to the issuing embedding endpoint, preserved all 160 write responses and added 320 clocks. Simply inserting that shim cannot remove the return crossing. [R25 embedding evidence](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/1e538c9247ad4e52cdc9a89831ad11013a4199d9/systems/ssd_npu/kv260_dma_evolve/verification/write-coalescer-v2/README.md)

Keeping physical HP0 at 125 MHz avoids this slow-client clock crossing but can cap the four-way vocabulary scan. The full trace records 2,785,323 HP0 read beats per op14 scan. Even at one beat every 8 ns with zero bubbles, this lane alone needs 22.283 ms per scan. The ideal proportional 200 MHz estimate from 3,145,849 scalar service clocks is 15.729 ms per scan. Across sixteen scans the conditional difference is 104.853 ms, before the other head operations are considered. A placement comparison must include full-vocabulary HP0 traffic alongside the local-write savings. [Scalar short16 service intervals](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/fba002944faaaa53b96962eeb565c5e4fefb3169/designs/gemma_decoder/tb/head_clock_share/result.json)

## Reproduction

Use Icarus Verilog 12.0, Python 3 and the original archived address trace. The command builds a small two-clock transport bench. Model weights and captured activation values are unnecessary. Each output case contains `events.csv` with timestamped handshake boundaries and `bus.csv` with every address, burst size, synthetic 128-bit payload, strobe, response and LAST value. The archived address trace has no original per-beat timestamps or payload data. R38's integrated test covers an embedding/head sequence and its separate FIFO stress verifies ordering and backpressure. Those tests use other traffic and timing contracts. [R38 test scope](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/f66fbab2b4fba518ff09f78f6bae5e39cce58485/designs/gemma_decoder/dual_head/spec.md)

```sh
git worktree add --detach /tmp/img03-short16-trace c9e44e1f978a7596c35abc9ca2a3c600aed4aaa8
A=/tmp/img03-short16-trace/designs/gemma_decoder/tb/ffn4/evidence/short16-lines1-24-12
cd designs/gemma_decoder/dual_head/tb/local_latency
nice -n 10 ./run.sh "$A/decode-local.csv.gz" "$A/axi.csv.gz" /tmp/img03-new-local-latency
cmp /tmp/img03-new-local-latency/result.json result.json
```
