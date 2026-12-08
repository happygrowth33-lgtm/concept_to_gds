# Separate the ordinary local master onto HPC0

This experiment evaluates the five-port alternative to the R38 two-clock head. The system-clock tensor master would use S_AXI_HPC0_FPD. Opcode 6 retains the R38 projection path through HP2. OP14, OP16 and OP17 continue to use all four head-clock HP ports. Head writes use HP0.

| ID | Decision requirement |
|---|---|
| HPC-1 | Establish the exact K26 PS interface, low DDR window, AFI fabric width, Linux physical addressing, cache attributes and the installed platform's security/translation permission for the new master. |
| HPC-2 | Preserve source address and byte lanes, command completion after the final R/B, system reset/epoch semantics, the tensor read-line flush and the shared-memory order before head admission. Keep HP2 compatibility for a genuine OP6 request. |
| HPC-3 | Compare fixed read and write response costs separately with exactly the same accepted payloads and byte enables. Audit crossing costs using latency at the original tensor demand/reply interface. State workload and timing bounds. |
| HPC-4 | Physical admission requires the actual security/translation policy for AFI0 at the exact DMA arenas. An RTL responder and the public PS IP address map alone cannot establish it. |

The decision is scoped to topology. The baseline has identical storage arenas, transfers and numeric kernels. A new PS slave port could remove the local HP0 FIFO and introduces an extra PS/CCI path. The memory controller and DDR remain shared. Resource and throughput conclusions require independent implementation evidence.

## Platform decision

**Hold the HPC0 board stage.** The installed PS IP supports the intended connection. The available platform evidence establishes low contiguous CMA addresses and the four existing HP routes. It leaves two properties open for HPC0: permission and identity for its AFI0 master on this boot, and inter-port visibility when a command hands a shared word to a different master. No physical candidate was queued.

| Boundary | Existing evidence | Proposed change or unresolved fact |
|---|---|---|
| PS and address map | R38 uses the K26 SOM 1.3 preset and PS IP v3.4. The preset leaves GP0 enable/width at their IP defaults of 0 and 128. The IP catalog exposes SAXIGP0/HPC0_DDR_LOW at zero with a default span of 0x80000000. The four HP spaces and the 64 KiB CSR at 0xa0800000 are explicit in the stage. | Enable GP0, create a fifth 128-bit AXI4 memory master interface and independent system-clock interconnect, connect saxihpc0_fpd_aclk and its reset to the 125 MHz domain, and assign only the low DDR segment. Verify the actual generated wrapper, clock and single segment after BD validation. |
| AFI | The resident overlay uses xlnx,afi-fpga with selectors 4–11 equal to zero for the HP ports. It has no dma-coherent or iommus property on the decoder node. | AFI0 RDCTRL/WRCTRL add selector pairs <0 0> and <1 0> for 128 bits. Selector programming governs width. It does not establish DMA isolation, SMMU translation, QoS or observer visibility. The new overlay and geometry need distinct image identity. [AFI width binding](https://lkml.iu.edu/hypermail/linux/kernel/2104.2/03661.html) |
| Memory and Linux | The resident driver rejects a dma-coherent node and a translated Linux IOMMU domain. It checks each coherent allocation with dma_get_sgtable, physical equality, and the exclusive 2 GiB ceiling. The board held seven arenas totalling 397,836,288 bytes. That preflight exercised allocation with the starter image. | Prove the actual TBU0 stream and DDR permission for the HPC master and the same physical pages across all arenas. HP0 uses TBU3 and DDR XMPU3. HPC0 goes through TBU0/CCI to the DDR ports used by the CCI. The available board receipts contain no boot-matched policy for that stream. [TBU mapping](https://docs.amd.com/r/en-US/ug1085-zynq-ultrascale-trm/TBU-Instances) [DDR protection instances](https://docs.amd.com/r/en-US/ug1085-zynq-ultrascale-trm/Instances) |
| Bus attributes | Each frozen HP wrapper drives AxCACHE=0011, AxPROT=000. The latter requests secure data accesses at the PL interface. The effective access classification at the PS downstream boundary depends on platform configuration. AXI IDs for the new port and the existing HP port are distinct PS master identities. | Keep AxCACHE[3:2]=00 for non-snooping HPC requests. Confirm the approved effective security/translation attributes and master ID for AFI0, including access-denied behavior. A Linux identity mapping on the CSR device alone cannot prove that result. [AMD coherency contract](https://docs.amd.com/r/en-US/ug1085-zynq-ultrascale-trm/APU-Coherent-Interfaces) [Master ID allocation](https://docs.amd.com/r/en-US/ug1085-zynq-ultrascale-trm/Master-IDs-List) |
| Ordering | Tensor writes issue AW/W and wait for B. Errors propagate, line fill checks RRESP/RLAST, and command boundaries flush its read lines. R38 carries accepted epoch and retirement between clocks. | The new path changes the upstream observer for local writes consumed by the next head and vice versa. AXI 0011 is Normal Non-cacheable Bufferable: an intermediate point may return B. If that point serves only the HPC path, a later head read through HP can reach DDR first. A dirty CPU cache line is unnecessary for this sequence. Establish a shared visibility point in both directions or qualify a separately costed nonbufferable handoff. Preserve error responses, including late errors, on that boundary. An A53 barrier, tensor line flush or matching AXI numerical ID on two ports supplies no proof. [Arm AXI memory attributes and completion rules](https://documentation-service.arm.com/static/68b03beb01ae952d9559f9eb#page=72) |
| RTL and resources | The ordinary master is local_* on lane 0. The projection engine is selected by cmd_op==6 on lane 2. The sealed 546-entry deck contains zero OP6 rows. Head writes use lane 0; head reads use all four. | Moving local_* alone removes the HP0 slow lane's AR/AW/W/R/B FIFOs. Their default eight-entry payload arrays total 2,944 bits, before controls and output registers. Retain the five HP2 FIFOs for OP6, the head command/retire bridge, and clocks of all four head ports. The PS-facing HPC interconnect, clock/reset fanout and revised typed CDC constraints also cost resources. Net LUT/FF, routed timing and power are unmeasured. |

A qualifying platform handoff must identify the kernel/firmware policy for the actual HPC master and bound the same physical arena intervals used by the head. A mixed-port test would put a fresh sentinel at a head-consumed address, perform the local write and successful retirement, then require the very next head read to return the new word. Reverse the direction, prefill the tensor line before the head overwrites it, and require a refetch. Exercise an errored fill, write response error, stale epoch, and late B so the token cannot publish on a failed command. These are open acceptance cases for a future HPC implementation.

## Bounded response-cost sweep

Eleven simulations used the R38 tensor mover and FIFO RTL and a digest-pinned R41 bench. Across all runs, 3,158 ordered local demands, their expected result words, and the full AXI bus payload matched. The bus had 129 16-beat ARs, 2,064 R beats, 1,131 AW/W/B writes, and 1,898 line hits. The fixed positive-latency responder makes first R eligible after 192 ns and B after 96 ns. Delay changes apply once per actual physical transaction. The direct control uses an 8 ns memory clock and the shared HP0 alternative uses 5 ns. Results compare tensor demand acceptance through reply, including fixed backpressure and line fill. They describe this clock/traffic model.

| Direct route extra AR-to-first-R / final-AW/W-to-B | Total added time for selected demands |
|---|---:|
| 0 / 0 ns | 0.000 µs |
| 40 / 40 ns | 50.400 µs |
| 48 / 48 ns | 60.480 µs |
| 56 / 56 ns | 70.560 µs |
| 48 / 0 ns | 6.192 µs |
| 0 / 48 ns | 54.288 µs |

At the four noncoincident head-clock phases, the existing HP0 FIFOs added 60.480 µs. Precisely coincident blocking-event clock edges added 62.544 µs in this simulator. The physical phase does not justify using the larger number for admission. At delays aligned to the 8 ns system clock, a proposed HPC path beats the four noncoincident cases when **129 × extra read ns + 1,131 × extra write ns < 60,480 ns**, with equal beat spacing and downstream backpressure. For delays between clock edges, use the next observed completion edge. Additional inter-beat stalls and any inter-port visibility fence consume this same budget.

On the earlier complete short16 trace, 125,504 line fills and 890,708 single-beat writes imply a conditional 48.778 ms credit if each saves 48 ns and all eligibility changes propagate to the critical path. This sensitivity is distinct from application timing. Keeping HP0 at 125 MHz and crossing the head preserves the existing local DDR route, but 2,785,323 head beats constrain an OP14 scan to at least 22.283 ms on that lane alone. R38 gives the head all four fast lanes and retains the measured local FIFO cost. The fifth-port option preserves the same four fast head lanes while putting additional latency, ordering and access-policy dependencies on the local path. [R41 local replay and placement comparison](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/02000a3/designs/gemma_decoder/dual_head/tb/local_latency)

Platform hashes and raw timing summaries are in `platform.json` and `response-cost.json`. Reproduce after generating the R41 `demands.txt` and `read.hex` with its frozen extraction procedure.

```sh
python3 response_cost.py "$R41/designs/gemma_decoder/dual_head/tb/local_latency/bench.sv" "$R41_INPUTS" "$NEW_RUN" > "$NEW_RESULT"
cmp "$NEW_RESULT" response-cost.json
```
