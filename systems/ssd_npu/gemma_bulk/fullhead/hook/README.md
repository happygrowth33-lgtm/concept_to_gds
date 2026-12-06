# Full-vocabulary KHH1 greedy runtime

The opt-in ARM64 backend replaces Gemma 3 270M Q8_0's complete 262,144 × 640 output projection when the FPGA scores identify an unambiguous greedy winner. The client receives an integer token ID. A normal context continues to expose its ordinary full logit distribution. A token-only context returns null from both public logit accessors.

## Data path and certificate

1. The private Gemma graph selects a single output vector from the pinned model's final plain, unadapted Q8 matrix. It has no post-projection softcap or other output operator. Native ggml quantizes the real hidden state into twenty 34-byte Q8_0 blocks. One special context may claim the process.
2. The callback `khh_head_raw` uses the [hardware ABI](../khh_user.h). It accepts the mapped weight base and actual activation, runs the complete projection in two disjoint partitions, and returns four signed Q40 candidates from each. Model identity and the driver/bitstream identity are checked by the parent runner. The host scans all 262,144 row scales once in warm-up to determine a valid per-block maximum.
3. The host checks the device response, validates both row ranges, exact beat counts, local rankings, tie ordering, validity masks and flags. It merges the banks' top scores and applies the bounded arithmetic gate to the global top two. A strict gap above twice the certified radius returns the token through a private scalar result. The certified performance path skips all original CPU vocabulary matrix-vector products.
4. If the numerical interval is ambiguous or a genuine arithmetic flag is raised, the original four-thread matrix operation runs on the actual input. The scalar consumer then picks the highest native logit with the lowest token ID at a tie. A failed transaction or malformed response invalidates inference. In qualification mode, even certified vectors run the original native full matrix and verify the winner. The archived model is fixed and the testing harness enforces its SHA-256.

The fallback matrix uses rows in their original representation. The public API never exposes a partial head. The private tensor reserves the original logit storage so fallback can execute without allocating a second graph; certified execution avoids populating or copying that distribution.

## Build and run

Use the matched experimental client and library together; the context parameter structure has a project-local option. Build in a fresh directory on ARM64 Linux using GCC 11.4 and the [pinned llama.cpp source](../../../gemma_board/spec.md).

```sh
./build.sh /path/to/pristine/llama.cpp /new/build-directory
```

Supply an independently audited plug-in via `LD_PRELOAD=/path/to/libkhh_user.so`; enable `KHH_ENABLE=1` and `GEMMA_SAMPLER=neon`. Use `KHH_VERIFY=1` for full native shadowing and `KHH_VERIFY=0` for physical timing. Blank or missing `KHH_ENABLE` runs the ordinary tuned CPU control. The caller sets the phases internally. For the fixed 16-token workload, a successful trial has one warm-up, one prefill and fifteen decode submissions.

The `KHH_HOOK` lines report calls, certified selections, native fallbacks, shadow checks and errors. `KHH_DECISION` reports IDs and Q40 scores for the top two, the common radius and the certified token for numerically evaluated decisions; -1 marks an ambiguous gap. This diagnostic history holds 32 decisions per process, sufficient for the frozen workload. The production bundle contains the client and backend libraries only.

The separate [software mock](mock.c) calculates the integer score for every row from the actual bytes, rounds each scaled block down to Q40, and ranks both row partitions. It exercises the host ABI and certificate without a board and is excluded from the deployed binary. Run the software-only qualification from an isolated process:

```sh
cc -O3 -march=armv8-a -shared -fPIC mock.c -o mock.so
python3 qualify_mock.py /path/to/bin /path/to/model.gguf mock.so \
  ../../../gemma_board/evidence/ollama.json ../../../gemma_evolution/holdout.json mock-evidence.json
```

## ARM software qualification

The short, storage and held-out prompts each produced the expected sixteen token IDs and decoded bytes across four modes. Native qualification checked all 51 projected winners, including three warm-ups. The certified path returned the same winners with zero native full-head runs. Forcing an ambiguous score triggered 51 native fallbacks. A falsely certified winner failed qualification, and an injected transport error failed inference. These checks ran in the ARM64 Linux VM using the pinned 270M checkpoint and the software device. KV260 throughput requires its own physical experiment. See the [per-prompt evidence](evidence/arm-mock.json) and [patched source checksums](evidence/patched-sources.sha256).
