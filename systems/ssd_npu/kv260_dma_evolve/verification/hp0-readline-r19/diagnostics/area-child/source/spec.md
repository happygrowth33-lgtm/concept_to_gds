# HP0 local read-line experiment

The control is integrated M4 29b79f25c8cfccabf56875ad9622e35e278cac34. Freeze the same seven-position image, recorded token and FFN payloads, and descriptor budgets. The only candidate change is a two-entry, fully associative, round-robin read buffer in the shared local tensor transport. Compare complete seven-position runs with the identical ideal and 24/12 responders. Predict fewer local read addresses on sequential runs. Sixteen demand beats per AR and <500 incremental LUTs are hypotheses. Report regression as well as improvement. Do not score board frequency or tokens/s from a simulated channel.

| ID | Requirement |
| --- | --- |
| RL-1 | A single aligned command returns exactly one 128-bit reply in issue order. Keep reply stable while stalled. Misalignment faults locally. The write channels handshake independently and preserve the original full-beat strobes. A producer updating a fraction of a beat performs its existing read/modify/write. |
| RL-2 | A miss may issue one 256-byte aligned 16-beat INCR burst, contained in one active registered DDR arena. A partial boundary line, unknown address, or unowned interval uses the original single beat. A fill cannot cross 4 KiB. |
| RL-3 | Serve hits only within a single serialized local descriptor. Drop both tags at a descriptor boundary, on loss of local ownership, and on synchronous reset. Drop the matching tag on any local write, even if the subsequent B fails. Preserve unrelated lines. Read-line behavior assumes sole active owner of each DMA allocation. |
| RL-4 | Capture the requested beat even if it arrives before the end of a fill. Fault only on its RRESP or a malformed burst. Discard the whole fill after any RRESP error so a later demand reissues. Drain late RLAST, reject early RLAST. Reset abort includes fabric reset, as in the baseline. |
| RL-5 | Compare accepted logical reads and returned data, committed bytes, final native outputs, original descriptor budgets, and independent physical bus counts. Record overfetch, AR counts, elapsed cycles and inferred RAM/LUT/FF with the chosen chip family. |
 
The scheduler accepts at most one descriptor and routes every local actor through this transport. Other PL engines gain their turn only after quiescent retirement. The GD4 driver serializes LOAD, BEGIN and TOKEN behind one mutex and supplies no mmap of its private DMA allocations. The active command owns the allocations until publication or fault quiescence. Out-of-band access to an owned DMA allocation would violate this interface; an alternative integration with concurrent writers needs a snoop or exclusion protocol. The candidate deliberately gives up cross-command reuse. The local stream reads vector, head, scratch, cache and rotary arenas (2 through 6). Regions 1 and 7 are outside this optimization.

For verification use directed boundary offsets, first/last beat, hits in both entries, replacement, writes and fault responses, descriptor/epoch changes with equal bases, all channel stalls, synchronous fabric abort, and a seeded randomized byte oracle. A bounded safety harness covers control signals and hit/reply stability. Check a hit after partial producer updates and a previously prefetched bad beat that becomes readable on demand. Physical comparisons include the containment logic; standalone cache counts are insufficient. Frequency, power and physical resource use require placement and routing.

### R19 area follow-up

Freeze the enabled two-entry design at 692b0fa and compare against the uncached M4 parent at 29b79f2 with the same flattened UltraScale+ scheduler, mux and AXI transport mapping. The four actor endpoints are black boxes in each mapping. Target fewer than 500 additional LUT1–LUT6 cells. Preserve read data, faults, the full-line eligibility decision at every legal 16-byte base, tag invalidation and AXI backpressure. Prefer equal request/response latency and measure any extra miss latency. Run the exhaustive boundary-offset fixture, arbitrary-address equivalence checks and the standalone randomized transport scoreboard before selecting a change.

The selected variant compares 256-byte line indices against each full 64-bit exclusive end and rejects an equal first index unless the base begins at byte zero. It implements the 32×128-bit cache in distributed RAM and captures a hit in the same response register used for other transactions. Lookup, miss issue, fill retirement, hits and fault responses add zero cycles relative to 692b0fa.

| Scheduler, local mux and transport | Raw LUT1–LUT6 | FF | RAM32M16 | RAMB18E2 | RAMB36E2 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Uncached M4 at 29b79f2 | 2,037 | 905 | 0 | 7 | 0 |
| Enabled line buffer at 692b0fa | 2,775 | 970 | 0 | 7 | 2 |
| Selected distributed-RAM variant | 2,383 | 969 | 10 | 7 | 0 |

Mapping used the same Yosys 0.64 `synth_xilinx -family xcup -flatten -noiopad -noclkbuf` fixture in all three cases. The selected variant adds 346 raw LUTs and 64 FFs over the uncached design. Charging eight LUT sites per RAM32M16 increases the estimated incremental occupancy to 426 LUT sites. The range-only wide-end variant used 2,621 raw LUTs with the original block RAM. A write-first, dual-port block-RAM variant used 2,388 raw LUTs and two RAMB36E2 blocks. These local synthesis counts do not measure timing, power, placement or application throughput.

Run `python3 designs/gemma_decoder/tb/readline/check_area.py NATIVE ABSOLUTE_NEW_BUILD` with the prepared seven-position deck. It derives the reference RTL and directed tests from pinned Git objects. The combinational SAT miter covers arbitrary probe addresses, independent arena bounds and session state. The sequential check first proves the original hit-select invariant from reset, then compares the transport outputs and cache memory. The regression checks 11,024 boundary probes, 9,925 non-reset clocks and 12 mutations. The independent 692b0fa full-system A/B measures the primary buffer architecture. This area variant has separate source and synthesis evidence.
