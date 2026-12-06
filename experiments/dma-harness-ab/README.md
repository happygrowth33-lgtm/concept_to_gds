# Does inherited bottleneck evidence improve DMA design?

One paired pilot tested whether giving a single Codex call three measurements from the DMA baseline improved its proposed RTL. The control received the design goal, interface behavior, edit schema and full DMA source. The profiled arm received the same text plus one sentence with the baseline's median descriptor latency, median final source response cycle and number of reads. Both calls ran concurrently.

The design parent is `58ad23338ec1bf8672c3d684c917ff2b2f6e0c12`. Commit `f5f20eb6e1ec19236e57bda9c781ae4f978db91c` froze both prompts, vectors, verifier, caps and baseline results before generation. Each call requested `gpt-6.2-astra` at low effort in an ephemeral read-only Codex CLI 0.172.0 session with user configuration and user rules omitted. The CLI reported turn usage and did not independently report the resolved model ID or cost. Neither arm invoked a model tool. Each got one attempt, a 90-second wall timeout, ten text replacements and a maximum accepted response of 12,000 UTF-8 bytes. The CLI did not enforce a generated-token cap. The measured input and output token counts differ.

| Arm | Four-page median cycles | Final source response, median cycle | Input / cached subset / output tokens | CLI wall seconds |
| --- | ---: | ---: | --- | ---: |
| Frozen RTL baseline | 290 | 165 | — | — |
| Codex control | 209 | 85 | 23,783 / 7,296 / 404 | 15.428 |
| Codex with inherited baseline profile | 209 | 85 | 23,820 / 7,296 / 413 | 15.439 |

Both candidates forward a successful memory response directly into an available NPU write request and issue the next source read when the previous local write completes. Their RTL text differs. Each saved 81 cycles (27.93%) on the primary metric. The inherited profile contributed **zero observed additional cycles saved** in this pair. A single pair does not estimate expected improvement on future tasks.

The metric covers 15 four-page descriptors within a 36-descriptor replay derived from Gemma activations. Two pinned synthetic suites add 44 valid, invalid, memory fault, reset and stall cases. The gate checks results, addresses, identities, counts, elapsed cycles and completion behavior through the frozen testbench, then checks exact suite populations. Each of the three implementations passed all 80 descriptor cases. Qualification here covers behavioral RTL. Full-model throughput, FPGA runtime, routed timing, power, and exhaustive correctness were outside this experiment.

## Evidence and offline replay

The two `*-prompt.txt` files contain the exact submitted inputs. The `*-response.txt` files record the emitted edits, the patches apply those edits to the parent RTL, and the `*-run.json` files contain provider telemetry and the independent gate verdicts. The per-arm candidate commit IDs identify the original local worktrees. The checked-in patches and parent history suffice to replay their exact content. `rtl-results/` contains the verifier reports and Icarus stdout for the baseline and both candidates. Unknown dollar amounts are JSON null.

Run from the experiment branch's repository root with Python 3, Git, Icarus Verilog and vvp available.

```sh
experiment="$PWD/experiments/dma-harness-ab"
scratch="$(mktemp -d)"
parent=58ad23338ec1bf8672c3d684c917ff2b2f6e0c12
rtl=designs/kv_npu_dma/rtl/kv_npu_dma.v
python3 "$experiment/verify.py" "$scratch/baseline-results"
for arm in control profiled; do
    mkdir -p "$scratch/$arm/designs/kv_npu_dma/rtl"
    git show "$parent:$rtl" > "$scratch/$arm/$rtl"
    (cd "$scratch/$arm" && git apply "$experiment/$arm.patch") || exit 1
    python3 "$experiment/verify.py" "$scratch/$arm-results" --candidate "$scratch/$arm/$rtl" || exit 1
done
```
