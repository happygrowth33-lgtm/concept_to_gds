# NEXUS SSD with an NPU chiplet

## Product boundary

Deliver an SSD with a controller die and a separate NPU die in one package.
The SSD remains the host-visible PCIe/NVMe endpoint. The first offload is an
embedding scan that returns record IDs and scores. The controller owns all
media access and authorizes every offload range. The NPU is a streaming
consumer with local scratchpad and work queues.

| Owner | Product scope |
| --- | --- |
| SSD controller die | PCIe/NVMe queues and completions, access checks, DMA/DRAM, FTL, NAND scheduling, ECC and persistence |
| NPU chiplet | Command receiver, scratchpad, vector filter and reductions, and an optional tensor engine using the existing INT8 tile as a starting point |
| Package and link | Full-duplex transaction transport with bounded flow control, link bring-up and reset recovery, test access, power and thermal budget |

An ordinary read follows host → controller → media → controller → host.
An offload follows host → controller → media → NPU chiplet → controller →
host. The controller owns completion publication and persistent state.

Evaluate NVMe Computational Programs and Subsystem Local Memory for the host
API. Evaluate UCIe streaming and available validated PHY, package, and adapter
options for the die boundary. The pilot uses an abstract transport and host
commands. [NVM Express Computational Programs](https://nvmexpress.org/specification/computational-programs-command-set/) · [UCIe specifications](https://www.uciexpress.org/specifications)

## Executable slice

Use `python3 systems/ssd_npu/simulate.py` from the workspace root. The host
queue supports one-record reads and range filter commands. The controller
prioritizes reads at media issue boundaries and allows one active filter.
Media service time, link serialization, credits and propagation, and
compute service time are parameters in `contract.json`. Link byte counts use
modeled message sizes, including an acknowledgment for every input record.
A real implementation can aggregate results and acknowledge completed chunks.

| ID | Deterministic check |
| --- | --- |
| CHIPLET-1 | Every submitted tag completes exactly once with its expected status and data. |
| CHIPLET-2 | The filter returns ordered record IDs and exact signed INT8 L1 distances inclusive of the threshold. |
| CHIPLET-3 | A chiplet link reset aborts the active filter, discards in-flight messages, preserves ordinary reads, and allows a queued filter to finish. |
| CHIPLET-4 | Reads and filters meet configured latency limits in the frozen synthetic scenarios. |

The 5 ns model timebase and service timings are assumptions. This system
simulation is separate from the measured 200 MHz timing of the GEMM tile.
It contains no PHY, clock-domain crossing, persistence implementation,
NVMe compliance, or package timing model.

## Integration and release

The first RTL integration should connect a controller-side scan DMA and an
NPU-side filter wrapper through credit-limited queues. Reuse the existing
`storage_filter` RTL and lock down chunk framing, matched-result ordering,
final completion, cancellation and stale-packet handling across a link
reset. Validate the command path, replay from independent traces, and
correlate latency and queue occupancy with this model before using it to
rank candidate architectures.

Harden the controller and NPU separately. Their release interfaces need
versioned bump maps, clock/reset/sideband semantics, timing and power views,
and package channel models. Separate die closures must be followed by
package-level signal/power integrity, thermal and test review, and board
validation on actual storage workloads.
