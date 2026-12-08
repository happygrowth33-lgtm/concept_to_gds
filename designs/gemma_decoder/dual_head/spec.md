# Scalar img03 dual-clock head candidate

HDC-1. Retain the frozen scalar img03 sources and normal single-clock build. The opt-in candidate moves the real four-lane op14/16/17 resident head to a second clock. The scheduler, host MMIO, local operators, read lines and legacy op6 engine stay in the 125 MHz system domain. Evaluate head periods 6 ns and 5 ns at nonzero phase. Frequency is an input to simulation, and physical closure is open.

HDC-2. Transfer one immutable 242-bit job including opcode, index, epoch, position, width, rows, all three input addresses and destination. Return all 125 bits including fault, identity, token and byte counts. The sender may change its input after acceptance. Command and retirement use Claude's two-toggle, bundled-data handshake. Register the complete receiving bundle before feeding the arithmetic or scheduler to limit each bundled-data timing path to one destination register bank.

HDC-3. The four external HP AXI ports, real head and final owner mux share the head clock. HP0 additionally serves the local transport and HP2 the legacy projection transport. Cross each slow master's complete AR, R, AW, W and B channels independently in order with two-clock FIFOs. The scheduler serializes engines through drained completions. Select the head from head-domain state only. Independently backpressure AW/W, allow multiple read bursts, and preserve RLAST, WLAST, WSTRB and error responses.

HDC-4. Either external reset assertion aborts both internal domains through a common asynchronous assertion fence. Release passes three flip-flops in each running domain after both inputs become inactive. Hold either input active for at least three rising edges of each clock to clear synchronous datapaths. The external AXI fabric must discard outstanding requests and responses on a destructive reset. The staged BD shares PS reset and MMCM lock across both reset controllers. A post-reset command must receive only its own completion and the scheduler must start a fresh epoch.

HDC-5. Test real op14 numeric token write with a bounded vocabulary, legal op16 and full-shape op17 numerical writes, invalid descriptors, an injected AXI error, retirement backpressure, changing source payload, active-job reset/restart and both shared HP slow paths. Compare committed payloads and physical transaction streams against the scalar reference under both clock profiles. Compile the full resident top and stage the two-clock Slim/Lima wiring offline. Full-device token replay, board rates, implementation CDC reports and routed slack remain separate verification steps.

## Clocking and constraints

HDC-6. The 200 MHz option defines the shortest clock period of 5 ns. This candidate budgets 3.5 ns of inter-bit skew on each Gray-pointer crossing, preserving 1.5 ns of margin relative to that period. The same 3.5 ns target applies at 166.667 MHz. A separate 5 ns maximum bounds every pointer and held command/retirement bit. The 5 ns bundled-data skew budget benefits from the request/acknowledge lifetime. Register attributes preserve the launch, capture and synchronizer banks. The Gray target is a project margin. RTL simulation is digital and provides no physical skew measurement.

HDC-7. The post-synthesis script counts 242 command bits, 125 retirement bits and 80 Gray bits across ten FIFOs. It rejects missing, duplicated and renamed indexed registers. Post-route it checks each driver's exact cell, active maximum-delay requirement and slack. The four first-stage toggle exceptions and the six asynchronous CLR exceptions are scoped to individual receiving pins. Each reset-clear input must trace to both expected reset origins. The normal destination-domain max/min paths are checked between the release stages and from the final release register to consumer pins. The staged BD separately walks the validated interface links, clock nets, reset sources and port associations for CSR and all four HPs. Vivado uses a positional sink for fan-in traversal and a sequential cell's clock pin is a legal timing startpoint. [Vivado 2022.2 fan-in semantics](https://docs.amd.com/r/2022.2-English/ug835-vivado-tcl-commands/all_fanin) · [Timing startpoints](https://www.xilinx.com/support/documents/sw_manuals/xilinx2022_2/ug903-vivado-using-constraints.pdf#page=130) · [Bus-skew reporting](https://docs.amd.com/r/2022.2-English/ug906-vivado-design-analysis/Bus-Skew-Report-Per-Constraint-Section)

The complete-HP-clock crossing competes with keeping the PS interfaces at 125 MHz and converting four heavy head masters. Moving the four HP clocks keeps the head datapath and its continuous read traffic on direct AXI channels. Only two slow shared masters require channel buffers. Each FIFO has eight payload slots and a registered destination output. The production scheduler drains the previous owner's traffic before selecting another endpoint. Both candidates use the original scalar numerical pipeline. The bounded responder scales with the modeled HP clock, so its command times cannot establish an end-to-end gain.

## Verification

| ID | Executed check | Result |
|---|---|---|
| HDC-1, HDC-5 | Scalar 125 MHz and eight independent dual-clock phase cases. Compiled full resident wrappers in the scalar, 166.667 and 200 MHz stages. | All nine bounded numerical witnesses matched. All three full tops elaborated against an explicit PS interface fixture. |
| HDC-2 | Real op16 640×1024 projected 4,096 native bytes. Full-shape op17 ran gate/up/down and wrote 2,560 native bytes. Op14 used eight Q8 rows and independently computed token 7. Seven system clocks of retirement backpressure, descriptor rejection, activation RRESP and write BRESP errors. | All expected payloads, epoch/index/position, read totals and strobed write totals matched. Ordered physical AR/AW streams matched per port. The compact eight-row vocabulary limits op14 coverage. |
| HDC-2 | Attribute-only derivative of Claude's bridge. Re-ran multiclock induction and cover with the original harness. | Induction and cover passed. Reset inputs are held inactive in this proof and metastability is outside the digital model. |
| HDC-3 | Both slow shared lanes accepted a 16-beat write with W preceding AW and ten four-beat ARs with R backpressure. Compared R/B errors and framing. A four-slot, two-bit FIFO instance ran formal bounded ordering/occupancy/stability checks for 16 steps. | Formal BMC passed. Cover reached five reads and seven writes at step 20. Four seeded production-width tests each transferred 10,000 145-bit words across the eight-slot RTL. No unbounded FIFO proof was performed. |
| HDC-3, HDC-4 | Real scheduler, cache-begin/embedding move endpoint, scalar two-line local transport, real resident head and four-port mux. ROM sequence 1, 2, 14, 2, 14. | Scalar and four dual-clock phases returned token 7, 1,280 independently checked FP32 values, five command retirements and zero stale completions. On dual clocks a head-only reset aborted a local transfer, a system-only reset aborted active head traffic, and a fresh epoch completed. The responder participates in each destructive reset. |
| HDC-4 | Direct native command replay aborted active reads, independently asserted each incoming reset and tested both release orders. | No queued retirement was published under reset. Fresh epochs matched the scalar witness. |
| HDC-6, HDC-7 | Two offline clock stages with 155 interface declarations each. Executed the generated construction Tcl on an object-graph fixture and the constraints Tcl on a mapped-cell/timing fixture, including 18 injected failures per clock. | The clean graph cases passed. Incorrect HP/CSR clocks, interfaces or resets, register omissions/replication, external/extra producers, wrong reset source, missing or shadowed timing exceptions, excessive skew and masked downstream reset timing were rejected. Separate source controls rejected a missing or corrupted BD checker before staging. These fixtures do not synthesize, time or route any device. |

The actual post-synthesis mapping, CDC and exceptions reports, routed skew, slack and resource cost remain unmeasured. The PS behavioral fixture exposes declared bus ports only. Full-device token replay and board results remain open. The R19 memory latency comparison used a separate responder and is independent of this candidate.

## Reproduction

Start from the frozen scalar img03 archive with SHA-256 `0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec`. Its stage manifest SHA-256 is `2fe058cf996587e5dedb6f059fa1a9baf79c22433a06452720376e83d0150dac`. Use the command below from the candidate worktree. Set `RUN` to a fresh absolute build directory. `SCALAR` is the extracted frozen stage, `PS_FIXTURE` is the frozen explicit-fixture `out/generated_wrapper.v`, `ARENA` is the archived `segments/projections.bin`, and `FIXTURES` is the native `ffn4-exact-run/fixtures` directory. The native inputs are digest-checked by the replay.

```bash
d=designs/gemma_decoder/dual_head
mkdir "$RUN"
python3 "$d/tb/check_stage.py" "$SCALAR" "$PS_FIXTURE" "$RUN/physical"
python3 "$d/tb/source_negative.py" "$d" "$SCALAR" "$RUN/source-controls"
python3 "$d/tb/check.py" "$RUN/numeric" "$ARENA" "$FIXTURES"
python3 "$d/tb/scheduled.py" "$RUN/physical/head-200" "$RUN/scheduled-single" single
python3 "$d/tb/scheduled.py" "$RUN/physical/head-200" "$RUN/scheduled-dual" dual
(cd "$d" && sby --prefix "$RUN/bridge" bridge.sby && sby --prefix "$RUN/fifo" fifo.sby)
iverilog -g2012 -s fifo_stress -o "$RUN/stress.vvp" "$d/gemma_clock_fifo.sv" "$d/tb/fifo_stress.sv"
for profile in "4000 2500 731 281" "2500 4000 2101 810" "4000 3000 1177 1027" "3000 4000 0 1981"; do
    read -r source_half dest_half phase seed <<< "$profile"
    vvp "$RUN/stress.vvp" "+s=$source_half" "+m=$dest_half" "+phase=$phase" "+seed=$seed"
done
```

The physical owner's standalone entry is `bash head-200/build.sh KV260_BOARD_REPO NEW_OUTPUT` from the resulting physical stage parent on its configured Linux Vivado 2022.2 host. The 166.667 MHz stage uses the equivalent `head-166.667/build.sh` entry. Each stage pins its RTL, Tcl, ROMs and wrapper identity in `SHA256SUMS`. No queue entry or device programming action is part of staging. The native witness, data hashes and executed stage manifest hashes are recorded in [the reproducibility receipt](results.json).
