# KHH2 full-head runtime contract

| ID | Required behavior and evidence |
|---|---|
| RT2-1 | Accept the four-port reply for exactly 262,144 contiguous Q8_0 rows of K=640. Port p owns [65536p,65536(p+1)), reads 65536 rows plus one padded activation, 2,785,323 beats. The transport owns ID 0x4b484832, feature bitmap 9 and mode 4 checks. |
| RT2-2 | Check every port, consumed byte geometry, ranks, ID range, uniqueness and ordering. Return a protocol error for a malformed response. Known arithmetic flags require native recomputation. A tie ranks lower ID first. Exhaustive rank placement, equal-score and invalid fixtures exercise the independent merge. |
| RT2-3 | From sixteen signed Q40 scores take global highest two. Reuse the validated arithmetic bound and authenticated model. Certify a greedy token only at a strict gap greater than twice the error radius. Native fallback computes all original CPU logits. |
| RT2-4 | Use the KHH1 external application protocol, evidence fields, workloads and timing boundaries. A real checkpoint in an ARM software device run shall yield the independently frozen output IDs and bytes in normal, native-shadow, certified and forced-fallback arms. Injected false winner and transport fault must be rejected. |
| RT2-5 | For throughput, measure the full model on the physical KV260 with token equivalence and independent CPU controls. Per-port RTL and clock/reset behavior belong to the device contract. |
