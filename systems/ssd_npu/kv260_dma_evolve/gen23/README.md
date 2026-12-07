# Deterministic Offline Checker & Summary for KV260 Gen2 and Gen3 Fixed Experiments

`analyze_gen23.py` validates and summarizes the pending fixed-image KV260 Gemma 3 270M Q8_0 experiments without board access or Vivado:

- **Gen2 (`0 / 1 / 4 / 17` actual FFN layer sweep)**: incoming capture directory `build/kv260-gemma-dma-evolve/board/gen2/model` (from `board/gen2_trial.py`, requested `PFL_LAYERS` in `{0, 1, 4, 18}`).
- **Gen3 (`QKV 0/18 × scalar/neon` converter sweep)**: incoming capture directory `build/kv260-gemma-dma-evolve/board/gen3/model` (from `board/gen3_trial.py`, fixed `PFL_LAYERS=18` -> `17` actual FFN layers, `PFL_QKV_LAYERS` in `{0, 18}`, `PFL_CONVERT` in `{"scalar", "neon"}`).

Any missing file, schedule deviation, digest mismatch, token/byte divergence, KHH1 certificate failure, cold-staging leak, nested-timing violation, noise-accounting mismatch, or signed Q40 dot-product discrepancy exits `1` and emits a structured counterexample receipt.

## Executable Commands for Incoming Physical Captures

Run from `/Users/brian/Desktop/Project/Concept_To_GDS` after downloading the board evidence directories to `build/kv260-gemma-dma-evolve/board/gen2` and `build/kv260-gemma-dma-evolve/board/gen3` (keeping `model/` inside its parent directory so the sibling `host-{before,after}.txt`, `head-{start,end,transport,fixtures}*`, and `prefill-{start,end,fixture*}*` receipts are verified automatically):

```sh
CHECKER=build/kv260-gemma-dma-evolve/gen23-analysis/systems/ssd_npu/kv260_dma_evolve/gen23/analyze_gen23.py

# 1. Validate and score Gen2 (0/1/4/17 actual FFN layers)
python3 "$CHECKER" gen2 \
  build/kv260-gemma-dma-evolve/board/gen2/model \
  --out build/kv260-gemma-dma-evolve/board/gen2/analysis.json \
  --failure-out build/kv260-gemma-dma-evolve/board/gen2/failure.json

# 2. Validate and score Gen3 standalone (or add --gen2 for same-queue L0/L18 cross-check)
python3 "$CHECKER" gen3 \
  build/kv260-gemma-dma-evolve/board/gen3/model \
  --gen2 build/kv260-gemma-dma-evolve/board/gen2/model \
  --out build/kv260-gemma-dma-evolve/board/gen3/analysis.json \
  --failure-out build/kv260-gemma-dma-evolve/board/gen3/failure.json

# 3. Combined Gen2 + Gen3 verification and summary in one pass
python3 "$CHECKER" both \
  build/kv260-gemma-dma-evolve/board/gen2/model \
  build/kv260-gemma-dma-evolve/board/gen3/model \
  --out build/kv260-gemma-dma-evolve/board/gen23-analysis.json \
  --failure-out build/kv260-gemma-dma-evolve/board/gen23-failure.json
```

Default pinned offline inputs (all SHA-256 verified before execution, overridable via `--gguf`, `--oracle-source`, `--ollama-oracle`, `--holdout-oracle`, `--baseline-runs`):

| Input | Default local path | Required SHA-256 |
| --- | --- | --- |
| Local GGUF | `build/kv260-gemma-board/build/local/model.gguf` | `e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881` |
| `independent_scores.c` | `build/kv260-gemma-dma-evolve/gen3-qkv/experiments/kv260-pfl1-prefill-layers/independent_scores.c` | `191271d5d28f73edffc0271e194f5836ab549ac1f52ac13a6fcde4389355974d` (Gen2 also accepts `0145e4e5…`) |
| `weights.json` (36 FFN tensors) | `.../gen3-qkv/experiments/kv260-pfl1-prefill-layers/weights.json` | `5cc755a590d4da185eb45f4c2e472fdd0162b3982d1ccf13caed905c94a631b3` |
| `qkv_weights.json` (54 QKV tensors) | `.../gen3-qkv/experiments/kv260-pfl1-prefill-layers/qkv_weights.json` | `aa524786a233b946736b1efc29c99af257e2a40e307af5b41d58e8cde840c465` |
| `ollama.json` (`short`, `storage`) | `<worktree>/systems/ssd_npu/gemma_board/evidence/ollama.json` | `7b613736c5a13d3abbb8983e87661b55bb9f404a45558d3c5c19fea908593957` |
| `holdout.json` (`holdout`) | `<worktree>/systems/ssd_npu/kv260_max_campaign/evidence/replay/holdout.json` | `9d7d80868ab35f613b1b18cc8c60abf6de61f40c37f6ca6ed209fe8ac6992ecd` |
| Prior accepted KHH1 baseline | `<worktree>/systems/ssd_npu/kv260_dma_evolve/baseline/runs.jsonl` | `c061ee9da771d5d2f600c38f38512ea4eb5897d0f0ae0b7513de770926c94940` |

## Enforced Invariants and Runner Gaps Closed

1. **Immutable schedules and actual layer counts**:
   - **Gen2**: 32 exact ordered requests (`4` qualification runs, `24` timed runs across `3` rounds × `2` search prompts × `4` arms, `4` untimed held-out runs). Requested `L0 / L1 / L4 / L18` must execute **`0 / 1 / 4 / 17` actual FFN layers** (`layers 0..16` for `L18`, because Gemma block 17 gathers a single logit position `n=1` before FFN). Any `layer=17` FFN event is rejected.
   - **Gen3**: 42 exact ordered requests (`6` qualification runs, `32` timed runs across `4` balanced Williams rounds × `2` search prompts × `4` arms, `4` untimed held-out runs). All arms execute `17` actual FFN layers plus `0` or `18` QKV layers (`35` active slots = `66,343,040` B inside the `64 MiB` coherent buffer) under `scalar` or `neon` conversion.
2. **Exact IDs, bytes, worker placement, and KHH1 certificates**:
   - Every request must match BOS + prompt IDs (`6`, `28`, `19`), all `16` greedy output IDs, exact UTF-8 `delivered_hex`, `eog=false`, `threads=3`, pinned pool `cpus=[0,1,2]` with 3 distinct TIDs and `poll=0`, `0 < prefill_s <= ttft_s < elapsed_s`, zero `PFL_FAIL`/`PFL_NATIVE`, zero KHH1 fallbacks/errors/flags, and strict `lead_q40 - runner_q40 > 2 * radius_q40` on all 17 head decisions (closing a gap in `gen2_trial.py`).
3. **Offline SHA-256 and signed Q40 trace replay (`independent_scores.c` + local GGUF)**:
   - Verifies every GGUF tensor SHA-256 (`36` FFN tensors + `54` QKV tensors), every raw `.json`/`.stderr`/`.trace.*` inventory and SHA-256 receipt, compiles installed `independent_scores.c` (`-O3 -fno-fast-math`), and checks all **`3,788,800`** Gen2 (`55` trace files) and **`10,311,680`** Gen3 (`210` trace files: `7,380,992` FFN + `2,930,688` QKV) signed Q40 outputs, pinpointing `(tensor, tile_first, row, token, expected_q40, observed_q40)` on any mismatch.
4. **Cold staging, TTFT, paired E2E, post-first decode, and holdout separation**:
   - Enforces cold first-use weight staging (`stage_ns > 0` and `quant_ns > 0` on `first == 0`) and zero restaging on multi-batch tail tiles (`stage_ns == 0` and `quant_ns == 0` on `first > 0`), single-port AXI read cycle lower bounds (`cycles >= 43*b + weight_beats`), and non-negative nested `PFL_RETURN`/`PFL_LAUNCH`/`PFL_ROLE_TIME` intervals.
   - Reports prompt-to-final E2E delivered tok/s (`32 / (short_elapsed + storage_elapsed)`) separately from post-first-token decode tok/s (`30 / sum(elapsed - ttft)`), paired TTFT deltas, and cold-staging share of TTFT/E2E.
   - Keeps the `19`-token `holdout` prompt strictly outside primary timed medians and rate gates.
5. **Native reference and promotion gate discipline**:
   - Gen2 evaluates the frozen `+3%` median paired E2E gate with all `3/3` rounds positive against in-cohort native `L0` (`0` FFN layers) and logs drift against prior accepted `baseline/runs.jsonl` (`9.1145` tok/s).
   - Gen3 contains **no in-cohort `FFN=0, QKV=0` full-native-body control** (`q0-scalar` and `q0-neon` offload 17 FFN layers). The checker reports paired 4-round Williams factorial contrasts (`q18` vs `q0`, `neon` vs `scalar`, `q18-neon` vs `q0-scalar`, and vs fastest `q0-*`) separately from full-native-body references (`baseline/runs.jsonl` and `--gen2` `L0`/`L18` parity), preventing standalone promotion over the native-body champion without native-body gate closure.
6. **Pre-request CPU noise (`host_before`)**:
   - Recomputes `cpu0..cpu2` busy fractions from raw `/proc/stat` tick deltas over `>= 0.75 s`, enforces the `<= 0.15` core-equivalent and `<= 15%` single-core quiet rule (plus parent `host-{before,after}.txt` maintenance process scan), removes `0` measurements, and classifies contended cohorts as `diagnostic_contended_physical` (`promotable: false`).
   - Default physical mode rejects synthetic manifests; `--allow-synthetic` is required for synthetic QA fixtures and stamps `synthetic: true`, `promotable: false`.

## Reproducing Checker Validation

```sh
python3 build/kv260-gemma-dma-evolve/gen23-analysis/systems/ssd_npu/kv260_dma_evolve/gen23/test_analyze_gen23.py \
  --write-report build/kv260-gemma-dma-evolve/gen23-analysis/systems/ssd_npu/kv260_dma_evolve/gen23/validation-report.json
```

See [`validation-report.json`](validation-report.json) for recorded verification of real archived Mac full-graph Q40 traces, labeled synthetic positive Gen2/Gen3 cohorts (`14,100,480` GGUF-backed signed Q40 scores), contended diagnostic handling, and `16` failing negative counterexamples.

## Observed Incoming Gen2 Physical Capture (`board/gen2/model`)

The incoming physical Gen2 capture at `build/kv260-gemma-dma-evolve/board/gen2/model` (`runs.jsonl` SHA-256 `8abf1bf67e3f7218bb301c2fc14f274cef0821300885efa6d019724fa1cf526b`, `manifest.json` SHA-256 `cff010d141c4f46949343024f38c360dc42ed47675c8d0a44d121761ba709c63`) was validated read-only and archived at [`gen2-physical-analysis.json`](gen2-physical-analysis.json):

- **Correctness**: `32/32` immutable cases in schedule and exact against frozen token/byte oracles; `544` certified KHH1 token decisions with `0` fallbacks and strict `2 * radius_q40` margins; `55` binary Q40 trace files (`3,788,800` signed Q40 scores) exact against `independent_scores.c` + local `model.gguf`; `0` tail-tile restaging leaks.
- **Primary timed medians (3 rounds, `32 / (short + storage)`)**:
  - `L0` (`0` actual FFN layers, native reference): `9.0905` E2E tok/s (`13.4358` post-first decode tok/s, `1.2873 s` pair TTFT, `0.0 ms` cold staging; Round 1 contended at `6.7604` tok/s).
  - `L1` (`1` actual FFN layer): `9.1640` E2E tok/s (`+0.561%` median paired vs `L0`, `13.5319` decode tok/s, `1.2757 s` pair TTFT, `4.839 ms` pair cold staging).
  - `L4` (`4` actual FFN layers): `9.2205` E2E tok/s (`+1.508%` median paired vs `L0`, `13.5839` decode tok/s, `1.2634 s` pair TTFT, `18.866 ms` pair cold staging).
  - `L18` (`17` actual FFN layers): `9.1909` E2E tok/s (`+0.841%` median paired vs `L0`, `13.4410` decode tok/s, `1.2489 s` pair TTFT: `-62.94 ms` on `storage` vs `+29.19 ms` on `short`, `83.382 ms` pair cold staging; diagnostic ex-cold-staging upper bound `9.4164` tok/s).
- **Held-out 19-token prompt (excluded from primary score, quiet windows)**: `L0` `8.8535` tok/s (`0.7048 s` TTFT), `L1` `8.7449` tok/s, `L4` `8.6943` tok/s, `L18` `8.8932` tok/s (`+0.448%`, `0.6896 s` TTFT, `40.815 ms` cold staging).
- **Gate & noise classification**: `diagnostic_contended_physical`, `promotable: false` (`unattended-upgrades`/`apt`/`dpkg` active on board across rounds 1–3, and all arms miss the `+3%` median paired E2E promotion gate over `L0`). `build/kv260-gemma-dma-evolve/board/gen3/model` was still pending at commit time; run command `#2` or `#3` above once `board/gen3/model` lands.

