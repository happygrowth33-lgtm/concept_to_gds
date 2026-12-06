# Five measured KV260 runtime candidates

All five candidates produced the required output on two search prompts and a third correctness prompt. None met the predeclared promotion rule. The champion remained the four-thread Genesis runtime at its original measured 8.866 output tokens/s. Each candidate descended directly from Genesis because its predecessor did not qualify.

| Generation | Change | Proposal | Parent tokens/s | Candidate tokens/s | Median paired gain |
| ---: | --- | --- | ---: | ---: | ---: |
| 1 | sampler → direct | Fallback after claude reply | 8.876 | 9.058 | +2.173% |
| 2 | cpu_tuning → a53 | codex | 8.884 | 8.966 | +0.930% |
| 3 | sampler → neon | Fallback after agy reply | 8.897 | 9.152 | +2.974% |
| 4 | ubatch → 16 | Fallback after claude reply | 8.859 | 8.883 | -0.160% |
| 5 | flash → on | codex | 8.862 | 8.881 | +0.302% |

Parent and candidate columns are median aggregate rates. The gain column is the median of the three paired ratios. Baseline and candidate order alternated to reduce order bias. Each of the 70 physical query executions reproduced independent model outputs. The extra prompt was held back from proposer input and checked for correctness. Its performance is excluded from the objective.

The strongest observed candidate used a NEON top-1 scan, delivering 9.152 tokens/s. Its paired gains were +2.974%, +2.701% and +3.015%. The middle value fell below the 3.000% promotion threshold. The G5 runtime logs show AUTO had already selected flash attention, so explicit enablement exercised the same effective attention backend. This leaves four trials with a distinct effective execution change and one configuration alias.

The five proposal CLI calls reported 73,779 engineering tokens. Claude reported $0.2234276 across two calls. Codex and Antigravity supplied no USD values, and no invoices were reconciled. These counts cover the five online proposal calls. They exclude coordinator work, offline verification, runtime implementation and hardware inference. Two Codex proposals parsed and selected a candidate. Both Claude replies and the Antigravity reply failed the single-object parser, triggering recorded deterministic fallback actions.

The CPU runtime pilot used a stable board image. In the related FPGA probe, offloading one actual query-projection row through MMIO was functionally correct and slower than the matched four-thread CPU. The measured 49.2 ms/row motivates examining transport/batching in a separately specified hardware campaign.

[Raw campaign and ancestry](evidence/lineage-01/report.json) · [Frozen thresholds](spec.md) · [Reproduction and continuation](README.md)
