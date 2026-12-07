# Split, read-only GGUF weight spans on the PFL HP2 port

The Gemma model packer writes three 16-byte-aligned images for body projections,
tied head/embedding, and vector coefficients. The projection image holds all
126 body matrices and occupies 106,536,960 bytes. A deployed software driver
owns activation and result scratch separately from the pinned weight image.
No per-command copy from the body image to scratch is necessary.

| ID | Contract |
| --- | --- |
| SPN-1 | `0x60` returns `0x53504e01`. Write the aligned weight start to `0x64` and select contiguous mode 0 or split mode 1 at `0x68`. Mode defaults to 0 after reset. `0x0c` is input start in contiguous mode and activation start in split mode. `0x10` continues to hold the exact sum of bytes consumed. |
| SPN-2 | Derive the activation and weight lengths independently from the validated PRG shape. In split mode require both spans to be 16-byte aligned, nonempty, fully below or ending exactly at `0x80000000`, and disjoint. In DMA return mode require the padded output span to be disjoint from both input spans. Software independently checks allocation ownership and the GGUF tensor row subspan. |
| SPN-3 | Consume the entire activation span, then the entire weight span in logical stream order. Start the weight DMA only after the final activation response has drained successfully. Program no new AXI reads after a failed activation phase. Arithmetic and both input streams must finish before the output starts. All AXI writes remain inside the checked output span. |
| SPN-4 | Successful commands return the same bytes and counters as the contiguous mode. Activation and weight ranges remain read-only for both successful and failed commands. Hold configuration stable while the transfer drains. A following command may change the shape, mode, pointer, and batch without global reset. |
| SPN-5 | Independently replay the exact model activation and weight bytes in distinct AXI ranges. Compare bit-exact Q40. Cover span adjacency, address overflow, source aliases, output aliases of either input, final input or output padding, and failed read/drain/restart. Keep the contiguous replay as a control. |

Software can use per-tensor bases into the packed body image to assign row
tiles. Each tile needs a start address aligned to 16 bytes and must own any
final padding through the aligned end of the source allocation. For L=20 a
contiguous tile begins on an even-numbered row. For L=32 or 64 every row begins
on an aligned boundary. A tile at an unaligned row index requires selecting an
earlier aligned row or using a separately allocated aligned copy for that
experiment. There is no read-modify-write over the pinned body image.

## Next physical comparison

The single-port implementation targets 125 MHz and a 128-bit HP2 path.
Before AXI backpressure, its wire ceiling is 2 GB/s. Traversing the full
106,536,960-byte body projection image once per decode position therefore takes
at least 53.27 ms. This term excludes prompt work, tensor traffic other than
weights, the vocabulary head, and CPU or programmable-logic compute.

The multiport candidate should compare two versus four populated HP channels
on the same pinned KV260 and model. Partition each tensor into disjoint,
alignment-checked row tiles. Broadcast the same captured activation to all
owners. Keep the physical result slice ownership disjoint and set global
completion only after every participating port's final write response.
The output head and the body share available HP ports over distinct phases
unless a measured concurrency hypothesis proves another mapping is better.
Change port ownership only when all accepted transactions for the prior phase
are drained. Preserve identity, order, and expected byte/row counts per port.

Use independent committed native traces, bus traffic and error-injection
checks before routing. Measure actual DDR bytes per clock, sustained GB/s,
stage wall time, and paired board token/s. A standalone head's measured
bandwidth is an experimental reference for port assignment, not a result for
this integrated multiport design.

The first integrated comparison keeps the qualified four-port KHH2 head
at 200 MHz and one SPN1 body port at 125 MHz. HP2 serves both engines over
SmartConnect with the required clock conversion. A software device-wide
lease prevents simultaneous head/body launches and is released only after
both engines are idle and prior DMA is drained. HP0, HP1 and HP3 serve the
head alone. This configuration can be qualified without adding untested
body lanes or changing the KHH2 math.

For the four-port body successor, each decoder port owns a one-token
projection worker and a row shard, retaining four total Q40 compute lanes.
A doubled or quadrupled DDR path needs multiple independent consumers.
A four-port reader feeding one 128-bit ingress cannot raise the body
peak rate. For the initial decode-only 4-way comparison use up to 1,024
rows per worker and scratch sized for a maximum of 8 KiB of results per
worker. Use the 16-byte alignment rule to choose contiguous, nonoverlapping
shard boundaries. A parent worker gives each port the same 16-byte-aligned
activation span and a distinct weight/output span. Wait for every worker
to quiesce before changing phase, including after a command fault.

For 106,536,960 weight bytes, the wire timing floor is about 26.63 ms on
two 128-bit ports and 13.32 ms on four at 125 MHz. The same pinned model
and DDR setup must verify physical throughput. Use the 11.996 GB/s measured
on four 200 MHz head ports as a calibration point for shared interconnect
and DDR traffic.

## Projection worker for a four-port body

A PFL instance with `DECODE_ONLY=1` accepts one token and up to 1,024 rows.
It uses one Q40 lane and one inferred 1,024×64 result RAM. The compact DMA
layout is one signed 64-bit word per local row. Read `0x6c` for maximum rows
at bit 8 and maximum batch in bits 7:0. `RESULTS_IN_URAM=1` requests UltraRAM
for the result banks with the same one-cycle read interface. The selected
fpga tool must separately verify UltraRAM mapping and timing.

Each worker has its own AXI read and write interface. The collective
controller uses nonoverlapping output spans and compares each worker's
observed byte, row and response counters before publishing success.
