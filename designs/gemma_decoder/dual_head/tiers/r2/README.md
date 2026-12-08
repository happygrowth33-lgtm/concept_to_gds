# R2 dual-clock Tier1 and Tier2 source stages

Four build-input archives incorporate the scalar img03 R2 repair for all four HP ports. For both AR and AW on HP0–HP3, LOCK is zero, QoS is zero and PROT is 010 (unprivileged, nonsecure data). Each archive elaborated as the complete 69-HDL-file resident top with an independently derived 171-port dual-clock PS interface fixture. Tier1 and Tier2 keep their respective R40 compute RTL. **The clocks in the table are targets. Actual dual Vivado wrapper generation, routed timing, physical CDC and board operation remain pending.**

| Candidate source | System / head targets | SHA-256 of uncompressed stage tar | Member inventory |
|---|---|---|---|
| [Tier1 166.667](results/tier1-166.667.tar.gz) | 125 / 166.667 MHz | `e9569d000d42bccef3b13d7244c8283943b621a259edad081e78f473709b7de7` | [SHA256SUMS](results/tier1-166.667.sha256) |
| [Tier1 200](results/tier1-200.tar.gz) | 125 / 200 MHz | `db341fb74a24fb87cd47c09222a603ac7b108bd7a4c9018e556b3fe1eb499a8f` | [SHA256SUMS](results/tier1-200.sha256) |
| [Tier2 166.667](results/tier2-166.667.tar.gz) | 125 / 166.667 MHz | `dfbab2ef924812f0dd52c76740d5df4c960fd4f24b076119bae831557dcbbc56` | [SHA256SUMS](results/tier2-166.667.sha256) |
| [Tier2 200](results/tier2-200.tar.gz) | 125 / 200 MHz | `58527dc0ec48d6c7dd42db3da60e4c8a30bee3251fe6743aa880ba8f76c4ffa1` | [SHA256SUMS](results/tier2-200.sha256) |

The receipt pins the compressed transport hash, uncompressed tar hash, SHA256SUMS digest, and compiled experimental overlay hash per candidate. Each source archive includes 99 input files plus SHA256SUMS. The generator uses sorted USTAR members with normalized ownership, modes and timestamps. Repeat construction from the scalar R2 input reproduced all four archives. Each experimental package has a unique firmware basename and compatible string. No runtime release-table entry or programmed payload is included. [Qualification receipt](results/qualification.json)

## Physical ancestry and evidence

The generator accepts the exact scalar R2 archive SHA-256 `f02db4b0d74e189701eb3d9f9c1e695faaa6603a4992c990b2645300dbad9f29` from physical commit `fb50247b35aa8a438bec6e1237e3c81d6463c0d1`, with decoder RTL `692b0fa99a6774530a119c5d3be207e87f4090b2`. It checks every scalar member and pins the dual-clock RTL and each tier patch before applying it. The resulting stage is compared file by file to that tier's published R40 manifest. Of 69 HDL files, the board adapter is the sole changed HDL file. The BD construction, synthesis/route Tcl, CDC constraints, command ROM, include files and initialized memories have their previous hashes. Other stage differences are the two port declarations, source identity, unique package/overlay names and pre-build validator. The four archived R40 manifests also reproduced through their original generator. R40's native operator replay remains evidence for those arithmetic sources. [R40 scope and verified compute sources](../results/README.md)

The independent declaration witness came from the actual scalar R2 Vivado 2022.2 `make_wrapper` output, SHA-256 `25908a09c4a6cf561e78eb4405c2d0e699fd72b41de1d856fb9ca952ad33547e`. Its module header matches 169 distinct declarations, including all LOCK and QoS pins even though the BD source originally requested these optional signals disabled. The offline check adds only `head_clk` and `head_resetn` outputs to those observed declarations. All four dual stage contracts match that independent 171-port list. The real scalar wrapper fails the dual check on those two missing outputs, as expected. The build reruns its Tcl declaration check on the actual `make_wrapper` product before synthesis. [Validation implementation](check_r2.py)

## Clocks, resets and failure controls

- The original BD graph attaches CSR, scheduler/local path and the PS HPM control clock to the 125 MHz system domain. All four HP SmartConnects, the four PS HP ACLKs, the head and its physical AXI mux use the second MMCM output. Each reset controller uses its domain clock, common PS reset and MMCM lock. A Tcl object-graph fixture checked the four physical net associations and rejected wrong reset, HP/CSR clock, AXI link, reset source and interface metadata.
- The linked RTL probe checked all 24 sideband values at the PS instance, board-to-decoder clock/reset wiring, command bridge clock/reset inputs, all four lane adapters, and the direction of all ten AR/AW/W/R/B FIFOs on shared HP0 and HP2. Holding one clock while pulsing the other verified independent three-edge reset release. Asserting either raw reset forced both local domains into reset. A scalar control result cannot establish these dual-clock behaviors.
- Six compiled mutations failed independently: secure ARPROT, floating AWQOS, nonzero AWLOCK, collapsed head clock, aliased head reset and reversed FIFO return clock. Both the physical build Tcl and the Python declaration checker rejected a missing head reset, reversed lock-port direction and narrow QoS. An unlisted HDL source and a swapped tier manifest also failed. The original head hierarchy checker verified four active compute lanes, native vocabulary/port configuration and READ_LINES=1. Icarus retained the pre-existing port-width pruning diagnostics in the compute hierarchy. [Per-stage results and control outcomes](results/qualification.json)
- Each frequency uses its original authenticated clock/route Tcl. Eleven CDC-constraint fixture cases per stage covered correct constraints, a reviewed primitive mode, and rejected missing register banks, wrong source/domain/reset, masked paths, negative slack or violated skew. Physical implementation must still establish actual clock generation and the two routed periods, active max/min paths, CDC mapping of the 447 individually timed bits, exception precedence, bus skew, and the behavior of the PS/SmartConnect fabric under destructive reset. Any unreviewed inactive primitive reset mode fails the staged gate. The source and offline fixtures provide no routed slack, achieved frequency or board throughput. [Dual-clock acceptance criteria](../../spec.md)

## Verify or regenerate offline

From this directory, the first command checks the published source bundle, including its 99 members. If the physical owner later supplies a generated dual-clock wrapper, the second checks its port declarations. The checker reports source and interface integrity only.

```sh
python3 -B check_archive.py tier1-200 results/tier1-200.tar.gz
python3 -B check_archive.py tier1-200 results/tier1-200.tar.gz --generated-wrapper "$GENERATED_DUAL_WRAPPER"
```

With the scalar R2 source tar and genuine scalar Vivado wrapper, regenerate the full matrix in new local directories:

```sh
mkdir "$NEW_STAGES"
for tier in tier1 tier2; do
  for mhz in 166.667 200; do
    python3 -B stage_r2.py "$SCALAR_R2_TAR" "$NEW_STAGES/$tier-$mhz" "$mhz" "$tier"
  done
done
nice -n 10 python3 -B check_r2.py "$SCALAR_R2_TAR" "$OBSERVED_SCALAR_R2_WRAPPER" "$NEW_STAGES" "$NEW_CHECKS"
cmp "$NEW_CHECKS/receipt.json" results/qualification.json
```
