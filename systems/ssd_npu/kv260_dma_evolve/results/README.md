# Clocks, traffic and footprint behind the campaign results

The [campaign index](../README.md#current-results) gives delivered and post-first rates. The two board cohorts include host prefill, the first output head, and the remaining 15 output heads in the warm inference interval. They exclude program startup and model staging. The short resident RTL interval begins with the first token submission and ends at the 16th observed MMIO output. Removing the first 26,236,982 clocks leaves 106,795,614 for the 15 feedback outputs. Reset and setup contributed a further 1,072 clocks outside the scored interval.

| Workload | Measured traffic | Allocation or staged footprint | Clock and logic footprint |
|---|---|---|---|
| Physical KHH2, current libc .18 | Four head DMA readers, 178,260,672 B per call, 2,852,170,752 B for 16. The six timed head requests used 17,113,024,512 B in 279,911,618 active fabric clocks, 12.22745 decimal GB/s. CPU-body memory traffic is outside these counters. | 178,257,920 B of unique head weights inside a 176 MiB allocation. | Head 200 MHz (2 × measured 99,999,999 Hz reference). Routed img04 uses 27,505 LUTs, 17,282 registers, 8 BRAM tiles, 9 DSPs. [Board rows](../roofline/khh2-libc18-control/requests.jsonl) · [Utilization](../../kv260_offline_matrix/physical/khh2-img-04-offline/utilization.rpt) |
| Physical Gen3b, both DMA arms | Two head ports read 2,852,148,736 B per 16 outputs. The separate prefill port read/wrote 47,419,936 / 3,342,336 B for short and 189,726,528 / 15,597,568 B for storage. All 12 timed requests matched the traffic for their prompt. CPU and OS memory traffic is outside these counters. | 176 MiB head, 64 MiB prefill, 256 KiB result buffer. Stock used coherent result memory. The candidate used a cacheable DMA allocation of the same size. | Head 200 MHz, prefill 125 MHz, same measured PL0 reference. Routed firmware uses 30,651 LUTs, 18,420 registers, 84 BRAM tiles, 13 DSPs. [Counter extraction and routed report hash](gen3b_counters.json) · [Clock and port wiring](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/9a3fb24579e46eb513baeb82db8fef90acbc8513/designs/kv260_live_prefill/fpga/build.tcl) |
| Resident img03, selected short RTL | Four 128-bit HP ports. The entire request read 5,122,994,432 B and wrote 18,509,184 payload B. After the first output the counts were 4,296,776,528 B read and 13,232,460 B written. All 11,431 commands are included. | 289,212,928 B in four verified immutable inputs. The package also declares 108,527,616 B for KV cache, 90,112 B scratch and 16 B reserved, for 397,830,672 B of logical arena lengths before allocation rounding or host overhead. | 125 MHz is the requested clock for the decoder and ports. The physical freeze and simulation share the selected sources. Whole-image routing, utilization, sustained DDR service and board timing are unmeasured. [Memory profile](../verification/resident-readline-r25/binding/profile.json) · [Physical freeze](../verification/resident-readline-r25/README.md) |

The M4 predecessor's Yosys map contained 104,165 raw LUT1–6 cells, excluding PS and SmartConnect. On a separately mapped tensor transport, the selected read-line change increased LUT1–6 by 738 and added two RAMB36s. Neither number measures complete routed img03 utilization. [Predecessor map](../verification/resident-ffn4-rope-m4/mapping/m4/resource.json) · [Transport comparison](../verification/hp0-readline-r19/README.md)

## Which ceiling applies to img03

For the traced img03 architecture, four 16-byte read ports at 125 MHz can accept at most 8.0 decimal GB/s of read data. A tighter bound uses its actual striping. For each sequential command, take the largest read-beat or write-beat count on any one of its four ports, then sum across commands. This assumes one beat per port per direction per clock, ideal overlap and zero command, arithmetic, DDR service or host delay. It counts full write beats even where only some byte lanes were enabled.

| Short RTL timing boundary | Observed MMIO clocks at 24/12 | Ideal transport-only minimum clocks | Simulated tokens/s at 125 MHz | Wire-only upper bound at 125 MHz |
|---|---:|---:|---:|---:|
| First submission through all 16 outputs | 133,032,596 | 81,623,568 | 15.0339 | 24.5027 |
| First output through the remaining 15 | 106,795,614 | 68,303,685 | 17.5569 | 27.4509 |

The 24/12 responder imposes minimum delays of 24 clocks to first read data and 12 to a write response. The short workload, port mapping and token count match on both sides of this table. Its wire-only column gives theoretical limits. Additional attainable throughput for this resident candidate has yet to be established. The 12.22745 GB/s board result characterizes only KHH2's high-concurrency head at 200 MHz. The older full-model 44.9-token/s scenario assumes 12.8 GB/s and context 32. Neither is a measured DDR service rate for img03's mixed traffic. [Historical roofline assumptions](../operators/full-npu/roofline/README.md) · [Exact denominators](matrix.json)

The demonstrated gains with matched physical controls are KHH2 versus its interleaved CPU control and Gen3b cacheable versus its stock module. Across the two separate hardware cohorts, image, partitioning and head port count changed. A physical img03 two-prompt comparison requires a completed bitstream and matched on-board timing.

## Replay

Run from this directory with Python 3.10+. The full short AXI trace is read from its existing immutable Git object.

```sh
git fetch origin refs/heads/evidence/kv260-img03-short16-24-12
python3 -B matrix.py | diff - matrix.json
```

With access to the private campaign collection and original Gen3b routed report, `python3 -B gen3b_counters.py /path/to/campaign | diff - gen3b_counters.json` rechecks the 12 source-log digests, the measured firmware and the resource counts. The original private inventory digest is bound by the [board result](../gen23/cacheable-return/measured-results.shareable.json).
