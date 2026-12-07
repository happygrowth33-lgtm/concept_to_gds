# Four-port head comparison

The standalone four-port implementation was routed previously under the identifier `khh2-img-04-offline`. The audited 200 MHz bitstream SHA-256 is `baccdc8b192613ff22e19d579073371e015ceebf1e1f1e844b13ecd6c9990c9d`. The qualifying overlay adds read-width settings for four ZynqMP AFI ports in `head4-afi.dts`; the paired firmware and device tree are an isolated package. The target must bind the AFI settings before running a 2-port smoke then two independent all-four-port signed fixtures. The kernel and head library digests are captured from this board.

The runtime uses 3 pinned workers, CPUs 0–2, polling 0. Each partition contains 65,536 contiguous vocabulary rows, each 680 bytes, plus a 688-byte activation prefix. Each call therefore reads 44,565,168 bytes on each of the four ports, totaling 178,260,672 bytes. The driver, compensated Q40 arithmetic and global winner certificate are checked by the full-model fixture and token oracle. Three paired rounds on the 6/28 input-token prompts compare CPU and FPGA. A 19-token heldout query and an independent native shadow of the physical short query follow. Report transport and decode separately. The two-port control runs under its own compatible KHH1 image with the original driver and similar userspace, so cross-image results are sequential sessions. No raw hardware address is user controlled.

With all prerequisites staged on the authorized KV260, `khh2-command.txt` gives the single bounded invocation. It restores the original starter firmware only after quiescence. Recompute the observed warm head service rates from the per-port/phase receipts with `python3 fourport_rates.py EVIDENCE_DIR`, and application gains with `python3 collect_summary.py EVIDENCE_DIR/model/runs.jsonl cpu head`. Only explicit successful outputs constitute measured comparisons.

On the December 8 board all 15 request outputs matched. The dedicated four-port vectors returned the expected values on all four independent DDR inputs, and each full request verified its per-port byte and row counts, weight checksums, head certificates and token delivery. Three matched CPU/FPGA rounds reported 10.375691 versus 6.914461 delivered tokens/s and 16.417601 versus 9.140845 post-first tokens/s (FPGA and CPU, respectively). The median paired delivered-rate gain over that native CPU control was 49.8093%.

Across the six scored FPGA requests, after excluding warmups, the device issued 96 full heads. Physical traffic was 17,113,024,512 bytes in 285,321,706 fabric cycles. The observed 99,999,999 Hz PL reference and routed 2× ratio give 11.995599 GB/s for device-active cycles, 11.975988 GB/s over driver time and 11.957855 GB/s over user ioctl time. The board's starter image was restored after pending reached zero.

## Adjacent two-port comparison

A separate run on the same board loaded the original two-port 200 MHz head immediately after the four-port run. Both used the same A53 three-worker policy, prompts, model and 16-token output length. All 15 command outputs in each session met the frozen token and byte oracle.

| Head | Application tokens/s | Post-first tokens/s | Fabric payload GB/s | ms/head |
| --- | ---: | ---: | ---: | ---: |
| Two DDR ports | 9.082929 | 13.326079 | 6.367006 | 28.01473 |
| Four DDR ports | 10.375691 | 16.417601 | 11.995599 | 14.88484 |

Four ports improved application throughput by 14.23% across the two sessions. The CPU-only controls measured 6.954545 and 6.914461 tokens/s respectively. Fabric bandwidth measures the weights and input bytes read by the active accelerator command. See `evidence/khh1adj-200` and `evidence/khh2-200` for source data and deployment receipts.
