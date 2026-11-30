# Near-data embedding filter

This pilot models a computational storage function that scans quantized
embeddings near stored data and returns only matching record IDs and scores.
It assumes a ready/valid link to a controller. Its input is an already-loaded
record and query. The RTL does not implement a storage controller or an ANN index.

| ID | Observable requirement | Evidence |
| --- | --- | --- |
| SF-1 | Each input handshake samples a 16-bit record ID, eight signed INT8 query lanes, eight signed INT8 data lanes, and an unsigned 11-bit threshold. Lane zero occupies the least significant byte. | Frozen workload vectors and scoreboard |
| SF-2 | Compute the exact L1 distance, `sum(abs(query[lane] - vector[lane]))`, in the range 0–2,040. Emit exactly one ID and exact distance when the score is at or below the threshold. Discard other records. | Independent Python reference, boundary vectors, and exact output scoreboard |
| SF-3 | Results preserve accepted record order. A result remains valid and its payload stays stable while the host deasserts ready. Under backpressure the block may deassert input ready. | Scoreboard, deterministic sink stalls, and inductive output stability |
| SF-4 | Active-high synchronous reset aborts work, clears valid, and masks both handshakes while asserted. | Inductive reset properties and suite resets |
| SF-5 | Handshake-to-handshake p99 latency and scan cycles must meet the per-workload values in the executable contract. Use a 10 ns target clock and the campaign's area and power bounds. | Cycle scoreboard, gate-level replay, and post-route metrics |

The sparse search workload has 12.5% selectivity by construction. The separate
evaluation workloads use an all-hit scan and a realistic failure mode where
the host stalls. All initial traces are synthetic and visible in the workspace.
Attach qualified trace data before making claims about production workloads.

Latency includes host stalls. The nearest-rank p99 is taken over returned
records within each workload. A scan runs from the first offered record
through the last input or output handshake, whichever comes last. Use the
clock target to convert cycles into time. The host payload estimate assumes a
baseline record of 8 vector bytes plus a 2-byte ID, and a 4-byte padded result.
It excludes query setup, DMA and protocol overhead, and all flash traffic.

Two interchangeable implementations use a one-stage elastic buffer or an extra
registered stage across the reduction tree. Keep both on the same clock,
floorplan, reference model, workloads, and PPA limits when comparing them.
