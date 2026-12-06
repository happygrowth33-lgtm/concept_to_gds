# Compound CPU host candidate

An independently specified compound experiment combined the Cortex-A53 tuned library with NEON top-1 selection. All 14 physical Gemma queries passed the independent token and byte oracle, including the held-out prompt for both arms. Three matched gains were **4.597%, 3.794%, and 4.076%**. Median warm application throughput was 9.245 tokens/s, against 8.897 for the original generic/native control. The compound host passed the predeclared gate of three positive pairs and ≥3% median gain. The clock remained at 1.333 GHz. The FPGA configuration was untouched. This compound run used index 6 to select the pair ordering; it is separate from the earlier single-field lineage.

To verify offline, copy this directory to a writable temporary directory, then run the frozen evaluator with the paths below from the repository root. The evaluator reads the archived board evidence and recomputes the expected verdict. For a new physical trial, select an unused output directory without an archived board.json and set the authorized KV260 SSH environment from the evolution runbook.

```sh
python3 systems/ssd_npu/gemma_evolution/evaluate.py \
  --campaign /tmp/cpu-combo --generation 6 \
  --parent-config /tmp/cpu-combo/parent.json --candidate-config /tmp/cpu-combo/candidate.json \
  --out /tmp/cpu-combo
```
