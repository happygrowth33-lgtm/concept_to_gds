# Hybrid img02 closed routed timing and failed board qualification

The board loaded the four-head-port, four-body-port hybrid img02 bitstream. Four shadowed qualification requests matched the frozen output for short and storage with both weight modes. The next request, the 19-token holdout in per-call mode, first disagreed at **generated token 8: expected 506, observed 496**. The independent output check stopped the trial before timed search or a resident-mode holdout. Neither arm has an accepted delivered or post-first score. The service restored the starter overlay and verified that all three candidate drivers and device nodes were absent. [Compact receipt](receipt.json)

The run used libc 2.35-0ubuntu3.18 and the same boot as the current KHH2 control, with three workers on CPUs 0–2 and polling disabled. Both the frozen holdout oracle and the independent KHH2 control produce token 506 at this position. On the heldout input, all 13,068 arithmetic samples across 2,142 matrix calls passed, and all 17 head shadow checks passed, including warmup. The head ranked 496 above 506 on the hybrid activation. With the native CPU body, KHH2 ranked 506 above 496. The subsequent four-arm board diagnostic reproduced this reversal only when both body projection paths used physical arithmetic. The host replay traced the change to scaled Q40 sums versus the A53 float32 accumulation order on this holdout. [Board arms, native fallback and independent software comparison](diagnostic/README.md) The first launch attempt had returned temporary exit 75 before the workload. [Current fixed-environment KHH2 board control](../../roofline/khh2-libc18-control/README.md)

| Routed hybrid metric | Result |
|---|---:|
| Worst setup / hold / pulse-width slack | +0.206 / +0.009 / +1.000 ns |
| Head-domain setup / hold, nominal 200 MHz | +0.206 / +0.009 ns |
| Body/prefill-domain setup / hold, nominal 125 MHz | +1.126 / +0.010 ns |
| Fully routed nets / routing errors | 134,394 / 0 |
| CLB LUTs / registers | 81,954 / 65,905 |
| BRAM tiles / URAM / DSPs | 78 / 8 / 30 |

Source revision `44d666df8d1108e2b28a70e92c23aaf280a6f1bc` and the originating source archive are bound by the physical gate. All 16 source-container artifact digests matched the exported files, including the programmed payload `72af9b074013d6b980f21d6cc88c4892f0e89b53b29d6551cf09e30c16c09292`. The design passed its emitted global, domain and route checks. The routed constraints include 85 separate CDC bus-skew groups. The original build did not emit a bus-skew slack report.

Each completed qualification checked 2,019 four-way collectives and 8,076 child operations. The kernel weight-copy counters reported 1,708,769,280 command-copy bytes in per-call mode. Resident mode copied 106,536,960 bytes once at staging and zero during commands. These counters describe weight movement. The output mismatch prevents any performance admission.

The three original guest checkpoints were removed after the physical gate and independent host archive clearance. The archived copies were rehashed during this review. Their logical total is 547,321,557 bytes. During unlink, guest free space rose by 547,336,192 bytes and host free space fell by 12,288 bytes. These are sampled filesystem deltas during a live VM session. [Verified checkpoints and footprint](checkpoint-recovery.json)

The archive contains only selected scalars and file digests. With the original local campaign and `dtc` available, run `python3 -B extract.py /path/to/campaign | diff - receipt.json` to check the source and all 16 physical products, replay the receipt bindings, recheck all 27 collected files, and compare the token sequences and rollback state. This command reads local evidence.
