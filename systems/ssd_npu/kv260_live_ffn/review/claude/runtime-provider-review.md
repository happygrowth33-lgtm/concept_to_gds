**Verdict:** the slowdown is almost entirely outside the head ioctl and also hits CPU-only runs. Its root cause is unresolved.

| Metric | Historical → replay |
|---|---|
| Head rate (tok/s) | 11.38 → 3.47 |
| Head apparent decode (ms) | 61.59 → 207.60 (+146.01) |
| Head ioctl (ms) | 26.44 → 28.04 (+1.60) |
| Outside ioctl (ms) | 35.11 → 180.14 (+145.04) |
| Head cycles/token | 5.631M → 5.640M (+0.16%) |
| CPU-only decode (ms) | 81.92 → 236.81 (+154.89) |

"Outside ioctl" is a residual (CPU, GGML, scheduling, waiting), not a measured scheduler cost. The table's rates equal 32/`request_s`; confirm that aggregation, since each run emits 16 tokens.

**Proven script deltas (high confidence)**
- Historical: `khh1/client`, default pool.
- Replay main runs: `affinity_client`, strict pinning to CPUs 0–3, poll=0.
- Arm order and mix also differ.

**Artifacts**
- **High, as staged:** bitstream, `khh.ko`, `libkhh_user.so`, `libggml-cpu`, model and original client match historical hashes.
- **Medium:** replay's `affinity_client` is the `0a0e…` file in the combo listing, a different binary from historical `46dc…`.
- **Unverified:** replay `libggml-base`, `libggml` and `libllama`. Loaded mappings weren't captured.

**Pin, poll, cgroup**
- **Poll:** pinned CPU-only elapsed was 4.198 s at poll=0 and 4.404 s at poll=50. One run each; changing poll didn't produce a speedup.
- **Pin/client:** untested as the cause. Unpinned/50 timed out at 65 s, but that is not the default pool.
- **Cgroup/scheduler/platform:** unresolved. Later idle data shows CPUs 0–3, `session-22.scope`, and `unattended-upgr` at 99.3% CPU. It can't be tied to the replay, and there is no historical cgroup or kernel record.

**One A/B for the board owner**

On an idle board, run the CPU-only short prompt in ABBA order from the same shell:
- **A:** `bulk-v1/khh1/client`, with `GEMMA_POOL` and `GEMMA_POLL` unset.
- **B:** `affinity_client`, pinned, poll=0.

Keep the other settings from `replay213.py`, use a 65 s timeout, and save `/proc/<pid>/cgroup`, `/proc/<pid>/maps` and top CPU processes during each run.

- **A fast, B slow:** the client/pool launch is implicated.
- **Both slow:** pinning isn't required for the slowdown; investigate platform, load or libraries.
- **Both fast:** the replay slowdown was transient or context-dependent.

Compare against historical short-prompt CPU runs, not the table's aggregate. Also check the replay's existing `original-default.json`, which wasn't supplied.
