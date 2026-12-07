# KV260 projection and greedy-head qualification

The acquisition targets the single combined `kv260-head4-body4-prefill.bit.bin` firmware. The body has three separately selectable execution modes. The fifth projection aperture at 0xa0300000 accepts batches up to eight positions. The four apertures starting at 0xa0100000 split matrix rows across four workers for each single position. A hybrid router sends each actual multi-position tile to the fifth aperture and each singleton to four independent workers. All three modes return signed fixed-point body results into the live Gemma graph and use the same four-port KHH2 greedy head. Embedding, attention, normalization, activation and residual operations still execute on the ARM. The acquisition measures full-model application throughput with this placement.

## Scope and frozen workloads

Pin the complete model, runtime, executable, modules, active firmware and owner-controlled output oracles before launch. The three production prompts contain 6, 28 and 19 input tokens including BOS. Each must produce 16 specified token IDs and identical delivered bytes. Source oracles are `full-runtime/systems/ssd_npu/gemma_board/evidence/ollama.json` and `full-acceptance/systems/ssd_npu/kv260_max_campaign/evidence/replay/holdout.json`. The runner fixes a canonical digest for each prompt, context and text.

Each invocation runs one warm-up singleton, one prefill and fifteen incremental forwards. Each forward executes seven matrices in each of 18 layers, followed by the tied 262,144-row output head. The final layer’s gate, up and down matrices each consume one gathered position. Omitting warm-up from performance timing and including its transfers in physical coverage gives the expected device totals below. Head transfers add 3,030,431,424 bytes per request, across 17 calls.

| Prompt | Fifth submissions | Fifth input bytes | Four-worker submissions | Four-worker input bytes | Returned body bytes, either mode |
|---|---:|---:|---:|---:|---:|
| Short | 2,142 | 1,813,765,344 | 2,757 | 2,333,471,616 | 21,707,776 |
| Storage | 2,511 | 2,123,419,104 | 5,463 | 4,595,677,056 | 42,771,456 |
| Holdout | 2,388 | 2,020,005,984 | 4,356 | 3,670,229,376 | 34,154,496 |

For the hybrid schedule the short, storage and held-out prompts respectively require **123, 492 and 369** fifth-aperture submissions plus exactly **2,019** four-worker singleton submissions each. Hybrid body input is 1,819,568,256 / 2,129,222,016 / 2,025,808,896 bytes. The validator checks the route’s global sequence, independent child-only sequence, geometry, port counters, maximum cycles and the immediately following parent tensor receipt. A missing router record or unexpected route fails the run.

These are expected traffic counts computed from dimensions. Each four-worker submission requires four contiguous child ranges, distinct ports, independent counters and terminal write responses. The checker validates the associated collective and host receipt, including the sum of the four input/output counts and the longest child cycle count. All modes require the correct KHH2 partition counters and score margin, zero fallback and exact tokens. Qualification runs compare three deterministic rows of every body matrix at every position against an independent Q40 arithmetic implementation on the live inputs. They also check the head’s winner against native full-head evaluation. Timed runs disable both shadow calculations.

## First stage and budget

Start with `smoke`, an uninstrumented native CPU control followed by a qualified short physical invocation per selected transport. At a **hypothetical** mean of 1–10 ms per body submission, the body alone would take 2.1–21.4 s on the fifth aperture or 2.8–27.6 s on four workers. Actual time also includes native operators, model startup, staging, 17 head invocations and shadow checks. These planning envelopes are conditional and are superseded by measured wall time. Each child has a hard 120 s cap. Each invocation of this runner has a 780 s acquisition budget, leaving 120 s of the 900 s board-owner envelope for teardown and restoration. If smoke and full are run in one 900 s lease, the owner must also bound their **combined** time. It is simplest to call `full` once, whose first four children in the standard four-arm comparison are the smoke stage. On a timeout or checker rejection, acquisition stops, keeps stdout/stderr and last validated results, and leaves the board owner to perform its guarded cleanup.

Full mode runs independent native CPU vs physical shadow checks for all three prompts. It then runs three matched blocks per prompt across KHH2-head-only, fifth-only, four-worker-only and hybrid hardware arms. Order rotates by round and prompt, with a reversal in round two. The resulting 12 qualification/control processes plus 36 timed processes form one bounded campaign. The native-only process per prompt supplies an additional exact CPU check. Every arm uses three pinned ARM workers on cores 0–2, the same 1.333333 GHz CPU setting, same model/client and same candidate backend DSOs. Each completed record reports application 16 / elapsed seconds and incremental 15 / (elapsed − TTFT) separately. The raw receipt logging overhead is included in measured wall time. `status.json` marks smoke only, incomplete evidence or full measured cohort. Ranking or promoting a candidate additionally requires the program owner's baseline, noise and product gates.

## Board-owner replay

The following entry point runs without elevated privileges after the board owner has verified and loaded firmware, device tree and target-kernel modules, completed standalone fixture checks, granted access to the appropriate devices, and taken the board lease. The source copies and SHA approvals must match the *loaded* objects. The acquisition verifies staged file identities and live binding aperture/telemetry. The owner retains its load and restoration logs alongside these results.

```sh
python3 prg1_trial.py full "$NEW_OUTPUT_DIR" \
  --transport all --firmware "$REVIEWED_BIT_BIN" \
  --body4-module "$REVIEWED_PRJ4_KO" --fifth-module "$REVIEWED_FIFTH_PFL1_KO" \
  --head-module "$REVIEWED_KHH2_KO" \
  --pins "$OWNER_INPUT_PINS_JSON"
```

Use a new directory to isolate an individual mode with `--transport fifth`, `body4` or `hybrid`. The fifth or four-worker individual modes require only their corresponding module argument. Hybrid requires both. Use `smoke` in place of `full` for an isolated short qualification. The pin file is a JSON object mapping absolute input paths to their pre-approved SHA256 digests, including every shared-library filename/symlink in the runtime directory. The owner signs or independently retains its inputs before execution. The default directory is `/home/ubuntu/gemma-kv260/dma-evolve-v1/body4/runtime`. All arms use the same KHH2-origin CPU backend SHA `83451e2af0fbc378464c5eb981193035bad9f3a751311578d87ea9df17d52d58`. The hybrid provider is pinned to `618d0325d55324794b222e5011285fdce3fbe66b210a41d3d67304b8053f7ca1`. It receives the other two DSOs through explicit absolute paths with the router alone preloaded alongside KHH2. See `board/body4-staging.log` for library pins and `board/fifth-build.log` for the compiled fifth-specific kernel driver. The old two-port KHH1 runtime does not satisfy this release. Preserve the sibling `*.invocation.json`, stdout, stderr, input manifest and status files for each campaign.

## Evidence boundaries

The native short prefill/decode graph and projection-capture indexes are in `full-runtime/experiments/kv260-full-runtime/{native-graph.tsv,projection-index.json,native-reference.json}`. The independent A53 commitment and sampled arithmetic reports are in `full-acceptance/systems/ssd_npu/kv260_full_acceptance/{matched-a53-commitments.json,projection-samples.json}`. Its private 19/38/787-position, eight-output cases are separate benchmarks, including a different 19-position prompt. The physical qualification checks sampled arithmetic on live inputs, native-head top-1 and all emitted IDs/bytes. Full physical logits, exhaustive numeric equivalence, Flash/RMS/vector operator residency, sustained NAND throughput and power are outside the measured scope. No current physical application evidence follows from generating or testing this runner.

Offline QA exercised all nine prompt/transport geometry combinations and deliberate wrong route, order, cycle, and tensor errors, malformed per-port and aggregate receipts, missing/extra retirements, two archived KHH2 head traces and rejection of an archived two-port KHH1 trace. The published body and head totals above are verification expectations pending a routed, accepted board image.
