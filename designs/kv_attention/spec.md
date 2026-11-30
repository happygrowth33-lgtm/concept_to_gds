# KV attention prototype

This synchronous block evaluates one query over up to four tagged KV pages.
The prototype uses one head, four query/key lanes and four value lanes.
It is a hardware step toward the SSD/NPU system, with already-authorized KV
pages supplied at a streaming boundary. Each accepted query produces a
rational attention output for the host to normalize.

| ID | Required behavior |
| --- | --- |
| KV-1 | A rising-edge request handshake captures the query, tag, epoch and page count (1–4). The block allows one outstanding query. A page handshake can occur only after the request. |
| KV-2 | A page holds four tokens, with lane zero in the least significant bits. The request query and token keys each pack four signed INT4 lanes. Token values pack four signed INT8 lanes. Each token has a validity mask bit. The sender computes causal or window eligibility before packing. |
| KV-3 | Accept pages in any order. A tag or epoch mismatch, page index outside the request's range, or previously accepted page index is discarded. A discarded page has no effect on the result or completion count. |
| KV-4 | For each eligible token calculate its integer dot product, clamp to [−8, 7], and assign weight `2 ** (clamped + 8)`. Return the exact sum of weights as unsigned INT20 and four signed INT28 weighted sums, lane zero first. An all-masked request returns zeros. |
| KV-5 | After consuming every distinct expected page, return exactly one result with the request tag and epoch. Hold valid, tag, epoch, denominator and numerator stable under result backpressure. |
| KV-6 | Active-high synchronous reset aborts all in-flight work. All handshakes are masked while reset is asserted. The sender must advance the epoch before reusing a tag with old pages still in flight. |
| KV-7 | Target 100 MHz with 1 ns input and output delays in Nangate45. Under continuous input and a ready sink, a legal transaction must finish within 128 cycles. |

The hardware numeric contract deliberately uses clipped base-2 weights rather
than the software experiment's FP64 softmax. This kernel does not establish
Gemma numerical fidelity. Normalization, Q/K/V generation, host command
handling, the die-to-die transport and page storage are outside this block.

## Architecture choice

The first implementation holds one page and serializes weighted accumulation
over four output lanes. Double buffering could hide page ingress wait states.
Two independent lanes with an integer sum merge could increase page service
rate. Both alternatives must satisfy the same transaction and arithmetic
contract. Compare them using the same traces and physical budgets; only the
single-page implementation is scoped to this build.

## Evidence plan

Use an independent integer oracle and directed and seeded-random simulation
for KV-1 through KV-7. Directed cases cover stale and duplicate pages,
out-of-order pages, clamping, empty masks, reset during accumulation and reset
while a result is stalled. Prove handshake masking and result hold using
formal assertions on the RTL. Repeat the numerical vectors against the mapped
netlist and compare measured cycles. Post-route timing and routing provide
clock and layout evidence on the research platform.

## Implemented results

The single-page implementation completed 69 checked queries per seed for
seeds 270 and 2027. RTL and mapped-netlist benchmark counts matched. The
four-page, unmasked maximum-weight case took 85 cycles. The one-page
all-masked case took 6 cycles. The epoch-blind RTL mutation raised an
unexpected result before the current request's expected pages arrived.

Yosys proved the reset and result stability properties by induction. Data
and tag correctness were evaluated by simulation against the integer oracle.
The 100 MHz routed build reported +7.728 ns setup slack, +0.096 ns hold slack,
4,810.08 µm² of instance area, 0.628 mW of estimated power, and zero
detailed-router violations. This is research GDSII. The build has no
foundry signoff results or package measurements.

Reproduce the main checks from the workspace root.

```sh
output="$PWD/build/kv-attention-gds"
make DESIGN=kv_attention PLATFORM=nangate45 BUILD="$output" NUM_CORES=4 check
make DESIGN=kv_attention PLATFORM=nangate45 BUILD="$output" netlist-sim
```
