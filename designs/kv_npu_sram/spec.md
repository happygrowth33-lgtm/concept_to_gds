# KV attention subsystem with a bus and local memory

A single host master loads a small KV snapshot through a memory-mapped port,
starts the existing attention kernel, and reads back the result. The bus, KV
memory and kernel share one rising-edge clock. This is the first local-memory
slice of the NEXUS SSD/NPU architecture.

| ID | Contract |
| --- | --- |
| KNS-1 | 32-bit word transactions use request and response ready/valid channels. One request may be outstanding. Every accepted transfer returns one stable data/error response until consumed. Misaligned and unmapped addresses return an error. |
| KNS-2 | The single-port, synchronous 32×32-bit KV memory occupies byte addresses `0x80–0xfc`. A read returns the stored word after a clocked access. A word is initialized by a successful write after reset. Host SRAM access while the kernel owns the port returns an error. |
| KNS-3 | A page occupies seven words. Word 0 has a four-bit token mask, words 1–2 hold keys, and words 3–6 hold values. Low words and lanes come first, as in the kernel contract. Pages are stored consecutively from offset zero. |
| KNS-4 | Start accepts a query and 1–4 pages if the subsystem is idle, the previous result was acknowledged, and all referenced words are initialized. The subsystem streams the selected pages, captures the exact result and retains it until acknowledged. Reject an illegal start or a configuration write while busy. |
| KNS-5 | Reset aborts an in-flight command and bus transaction, invalidates all KV words, clears busy/done and masks request-ready and response-valid during reset. A new command must reload its pages. |
| KNS-6 | Aim for a 100 MHz routed build. The fully visible four-page fixture must finish within 160 cycles from the accepted START write to the first completion-status read that observes done, with continuous status polling and an always-ready response sink. |

| Byte address | Access | Semantics |
| --- | --- | --- |
| `0x00` | R/W | Read status, bit 0 busy and bit 1 done. Write 1 to start, 2 to acknowledge. Other commands error. |
| `0x04` | R/W | Query in bits 15:0. |
| `0x08` | R/W | Page count [2:0], tag [10:3], epoch [14:11]. |
| `0x0c` | R | Weight denominator, zero extended. |
| `0x10–0x1c` | R | Four weighted sums, sign extended. |
| `0x20` | R | Epoch [11:8] and tag [7:0]. |

Result registers return an error until done. All successful writes return a
zero data word. The bus master keeps each request stable through its handshake.
The controller loads an immutable image before start. Writes while busy are
rejected, including query and configuration updates. The kernel arithmetic
is inherited from the [KV attention contract](../kv_attention/spec.md).

The routed memory is built from standard cells. Its synchronous RTL boundary
allows a hard SRAM macro to be substituted with a matching timing model and
physical views. The single port serializes host access and page fetches,
which keeps this first design small. A dual-port or ping-pong buffer could
allow concurrent page staging for a later command. A production bus bridge
and chiplet transport sit outside this prototype.

Synthesis preserves the attention kernel as a module. A flattened synthesis
produced unknown accumulator bits in four-state gate-level replay, while the
preserved module passed the synthesized-netlist replay without modifying the
kernel RTL.

## Verification and reproduction

The bus proof assumes a sampled reset on the first formal clock. It proves
reset masking and recovery, mutual exclusion of an exposed response and a
new request, and stability of an unconsumed response. The bus replay checks
address decoding, SRAM readback, start gating, busy-port protection, reset
during execution, and results against the independent kernel reference.
The mapped netlist replays the same bus stream. The 160-cycle check excludes
host page loading and result-register reads.

From the workspace root after `make setup`:

```sh
output="$PWD/build/kv-npu-sram-hier"
sources="$PWD/designs/kv_attention/rtl/kv_attention.v"
sources="$sources $PWD/designs/kv_npu_sram/rtl/kv_page_sram.v"
sources="$sources $PWD/designs/kv_npu_sram/rtl/kv_npu_sram.v"
make DESIGN=kv_npu_sram PLATFORM=nangate45 RTL_FILES="$sources" BUILD="$output" NUM_CORES=4 check
make DESIGN=kv_npu_sram PLATFORM=nangate45 BUILD="$output" netlist-sim
```

## Implemented results

RTL and final mapped-netlist replay matched for both seeds, covering 1,685
bus requests and 30 completed queries in total. The four-page benchmark
took 102 cycles in both replays. The checker rejected the busy-port access
mutation, and the bus properties passed induction.

The 100 MHz Nangate45 route reported +7.762 ns worst setup slack,
+0.094 ns worst hold slack, 17,360.8 µm² instance area, 2.862 mW estimated
power and zero detailed-router violations. This is research GDSII.
Foundry DRC/LVS and package signoff were outside the build.
