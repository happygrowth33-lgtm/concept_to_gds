# Combined image lineage

Image 01 stopped in Vivado 2022.2 before a block design was built. The original Tcl script read `head_dir` before initialization. The retry at Git commit `a632f563eab7eb8354356b6aa737f9a61034331e` corrects the argument parser and stages the two-port output head and the four-lane FFN on the same programmable device. The hardware worktree contains the [frozen combined design](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/a632f563eab7eb8354356b6aa737f9a61034331e/designs/kv260_live_prefill) and the [first failure and subsequent simulation evidence](https://github.com/happygrowth33-lgtm/concept_to_gds/tree/5a98107/designs/kv260_live_prefill/evidence).

The common image uses distinct clock domains and control windows. The acceptance evidence requires the routed clock relationship and physical readback on the board. The independent CPU model, RTL replay, raw firmware and measured application workload each have separate provenance.
