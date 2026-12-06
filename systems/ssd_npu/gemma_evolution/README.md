# Paired Gemma runtime evolution on KV260

The controller launches a read-only Claude, Codex or Antigravity CLI for each generation. It supplies the exact current champion SHA, its measured profile, results of earlier candidates and legal changes. A malformed or unavailable reply triggers the recorded deterministic fallback. Each candidate commit changes one executable runtime setting. The board evaluator runs both configurations and updates the champion branch only on a passing verdict.

The physical control is Gemma 3 270M Q8_0 with four Cortex-A53 decode threads. The separate FPGA projection probe is input evidence for the proposer. This pilot changes software and compiler code generation on an unchanged board image. See the [frozen acceptance rules](spec.md), [CPU baseline](../gemma_board/README.md) and [cross-module adapter proposal](external_candidate.md).

## Reproduce on the board

1. Use the exact [model and llama.cpp revisions](../gemma_board/spec.md). Build in an ARM64 Ubuntu 22.04 environment with GCC 11.4 and CMake/Ninja using `./build.sh /path/to/pinned/llama.cpp /absolute/build-directory`. The local measured binary package is retained under the worktree's ignored build directory. Binary layout, toolchain and build paths can affect byte identity. The frozen trial requires the [matching artifact digests](binary-manifest.json). An independently rebuilt, byte-different stack needs a new baseline.
2. Stage `model.gguf` at `~/gemma-kv260/model.gguf` on the target. In `~/gemma-kv260/evolution-v1/`, unpack the two runtime directories from `gemma-evolution-runtime.tar.gz`, plus `board.py` and `binary-manifest.json` from this directory. Keep the board on the measured userspace clock at 1,333,333 kHz. The executor rejects differing model, runtime or clock identities.
3. On the orchestration machine set `KV260_SSH_ARGV` to a JSON array of the SSH arguments for the authorized device. For example, `["ssh","-F","/absolute/path/to/pinned-ssh-config","kv260"]`. Pin the board's known host key and use batch-mode public-key login in that config. No credentials enter the repository. Give this campaign the exclusive board slot.
4. Start from the full Genesis SHA below. The controller creates scoped candidate branches and a champion branch. A Git-common-directory lock serializes campaigns sharing the same Git object store. To run a fresh independent campaign use a separate clone. Use the same evidence directory when resuming an interrupted run.
5. Retain campaign inputs and metrics from `ROOT/generations/gNNN/`. The evaluator runs every layer, compares all token IDs and bytes, and records three ordered two-prompt pairs plus an extra correctness prompt for each arm. It checks the private prompt after timings. Protocol and scoring data are in [evaluate.py](evaluate.py) and file digests are saved with each verdict.

Run from this directory after staging the source and executing customer-approved board setup.

```sh
python3 evolve.py --genesis b250f2c19be343ad05991933997dfef301a3e05d \
  --root /absolute/path/to/campaign --limit 5 --cli-timeout 60
python3 export_live.py /absolute/path/to/campaign /absolute/path/to/existing/live-monitor-root
python3 verify_archive.py /absolute/path/to/campaign
```

The limit counts new attempts in that invocation. To schedule another on the existing lineage use the same root, Genesis and repository with the desired number of additional attempts. The next mutation starts from the latest promoted champion. The archive verifier rechecks raw outputs, timings, decisions and candidate Git parents locally. Fetch the experiment's candidate branches before verifying a remote copy. The live exporter can be run repeatedly while a campaign is active. It publishes oracle-checked measurements and observed engineering-token use. It attaches a model name to candidate throughput only when that provider actually supplied the accepted proposal syntax.
