# AI-native storage design workflow

An executable contract and deterministic evaluation are the authority.
Agents propose architectures, write candidate RTL, and diagnose failures.
For small parameter sweeps, submit the alternatives directly and spend the
agent budget on architectural choices. This is the same division of labor
at block or subsystem scale. [Architect Labs' executable contract in Frostbite](https://architectlabs.com/blog/frostbite)

The pilot assumes **near-data embedding retrieval**. The first vertical slice
is an exact L1 distance filter on eight signed INT8 lanes. Storage-side
similarity search and controller-side data placement are established topics
in computational storage, but the preferred operator depends on the real
workload. [IBM Research on in-storage similarity search](https://research.ibm.com/publications/ssd-controller-architecture-for-similarity-search-in-vector-dbs)

## Run the pilot

The tool setup is in the [workspace README](../README.md). Run the contract
against the single-stage and pipelined implementations, then export the
measurement evidence.

```sh
.tools/venv/bin/python scripts/campaign.py storage-pilot --design storage_filter \
  --candidate-rtl designs/storage_filter/variants/pipelined

.tools/venv/bin/python scripts/storage-report.py build/campaigns/storage-pilot \
  --output build/campaigns/storage-pilot/measurements.json
```

A rerun with the same name retains the archived candidates. Omit the import
flag to inspect the current result. Add `--agent-rounds 2` to run two live
Codex rounds for the same frozen contract.

The [behavioral spec](../designs/storage_filter/spec.md) maps requirement IDs
to verification. The [machine-readable contract](../designs/storage_filter/contract.json)
defines suite roles, sink schedules, clock target and per-workload cycle and
p99 limits. The [campaign budgets](../designs/storage_filter/targets.json)
add area, estimated power and gate-level requirements. The reference model
checks consistency with the synthesis and timing inputs before emitting
vectors.

The report compares every passed candidate against the same archived
contract. It cross-checks RTL and gate-level metrics and includes hashes for
the contract, logs and layout. The Pareto list compares cell area, estimated
power, and each workload's cycles and p99. The campaign winner uses the
selected area-first or power-first objective after the hard gates pass.
PPA comes from a Nangate45 research flow. The power value is an estimate
using default switching assumptions.

## Use a real trace

For a new campaign, add a workload to the contract with a `trace` filename
and put the JSONL file in `designs/storage_filter/traces/`. Set `records` to the
file's row count and update the total campaign cycle cap to the sum of suite
caps. The model reads one record per line. Here is a two-lane pattern padded
to the eight-lane interface.

```json
{"query":[1,2,0,0,0,0,0,0],"vector":[-1,3,0,0,0,0,0,0],"threshold":3}
```

The input source offers records continuously. The sink schedule is in the
contract. For device-level performance work, capture timing and concurrency
traces as well as data values. The bundled evaluation workloads and seeds
are visible to the agents. Real holdout data can stay with the release owner
and be replayed independently before selecting a design.

## Contracts for a full storage chip

| Boundary | Contract to verify | Measurement |
| --- | --- | --- |
| Application and operator | Numeric format, distance or ranking rule, exactness or recall target | Recall or exact-match rate, query throughput, p50 and p99 at a stated request mix |
| Controller and compute | Command completion, ordering, buffering, retries, cancellation, and backpressure | Queue-depth sweep, SRAM traffic, stalls and QoS under concurrent workloads |
| Flash and persistence | Mapping and recovery semantics, error handling, and writes acknowledged across power loss | Flash traffic, write amplification, recovery time and fault-injection results |
| Physical and system | PDK, memory models, clocks, power states and signoff deliverables | Post-route timing and congestion, activity-based power, and measured bytes or joules per query |

The pilot exercises the operator and a ready/valid boundary. A device-level
model and controller integration are needed to measure flash traffic, NVMe
behavior, persistence, or system-level efficiency. The SNIA computational
storage model is a useful reference at that integration boundary.
[SNIA Computational Storage Architecture and Programming Model](https://www.snia.org/educational-library/computational-storage-architecture-and-programming-model-v11-2025)
