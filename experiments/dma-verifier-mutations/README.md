# DMA verifier mutation audit

The unchanged evaluator at `f5f20eb6e1ec19236e57bda9c781ae4f978db91c`
caught two of three predeclared wrong RTL variants of the DMA parent
`58ad23338ec1bf8672c3d684c917ff2b2f6e0c12`. The experiment plan and
patches were frozen at `c0722cfc8fed3ee4ff34cd95f2a7cfbfa2a09f7f`.

| Variant | Exact frozen gate | Observation |
| --- | --- | --- |
| Unmodified control | Pass, 290 median four-page cycles | All 36 Gemma and 44 synthetic descriptors satisfy the original checks. |
| Eight-byte source stride | Reject | Second Gemma read used base + 8. KDMA-2 requires base + 4. |
| Ignore source error | Reject | Seed 1958 catches an unexpected read at zero-based index 6 after the error at index 5. The separate all-suites run also finds it with seed 598. The Gemma suite contains successful descriptors only. |
| Clear tag bit 7 | Pass, 290 median four-page cycles | All original tags are in 1–43. A separate legal descriptor with tag 0x81 returns 0x01 on the mutant and 0x81 on the control. |

The supplemental Yosys protocol induction completed for all four RTLs. Its
invariants check handshake masking, exclusion and retention. The high-tag
witness checks descriptor identity separately and leaves the frozen gate
unchanged. This is a mutation sanity check of a selected RTL evaluation.

## Reproduce the original gate

Check out this experiment in a fresh worktree that has both Git objects
available. Run the following in that worktree using Python 3, Git, Icarus
Verilog and Yosys. The results under `v1/` include the exit codes, original
verifier JSON and assertion excerpts.

```sh
exp="$PWD/experiments/dma-verifier-mutations"
rtl=designs/kv_npu_dma/rtl/kv_npu_dma.v
mkdir -p build
out=$(mktemp -d "$PWD/build/dma-audit.XXXXXXXX")
mkdir "$out/frozen"
git archive f5f20eb6e1ec19236e57bda9c781ae4f978db91c experiments/dma-harness-ab |
    tar -xf - -C "$out/frozen"
gate="$out/frozen/experiments/dma-harness-ab"
git diff --quiet HEAD -- "$rtl" || exit 1
cp "$rtl" "$out/parent.v"
trap 'cp "$out/parent.v" "$rtl"' EXIT
for name in control stride8 ignore-response-error truncate-tag; do
    cp "$out/parent.v" "$rtl"
    test "$name" = control || git apply "$exp/$name.patch"
    python3 "$gate/verify.py" "$out/$name" --candidate "$PWD/$rtl"
    printf '%s frozen gate exit %s\n' "$name" "$?"
    iverilog -g2012 -s kv_npu_dma_tb -o "$out/$name/witness.vvp" \
        "$rtl" designs/kv_npu_dma/tb/kv_npu_dma_tb.v \
        designs/kv_npu_sram/rtl/*.v designs/kv_attention/rtl/*.v
    vvp "$out/$name/witness.vvp" "+vectors=$exp/v1/tag-bit7-witness.txt"
    (cd designs/kv_npu_dma && yosys -Q -s formal/prove.ys) > "$out/$name/formal.log"
done
cp "$out/parent.v" "$rtl"
trap - EXIT
```

## Shadow V2

The shadow gate adds a separate sweep of all 256 tag values through the
unchanged testbench. It holds the request address, four-page snapshot, query,
epoch and expected arithmetic constant. The plan and a distinct bit-6
truncation challenge were committed in `1d9a726` before the first V2 run.

| Variant | Exact V1 | Shadow V2 | First missing or incorrect tag |
| --- | --- | --- | --- |
| Unmodified control | Pass | Pass, 256/256 | None |
| Eight-byte source stride | Reject | Reject | V1 address assertion |
| Ignore source error | Reject | Reject | V1 source fault assertion |
| Clear tag bit 7 | Pass | Reject | 0x80 returned 0x00 |
| Clear tag bit 6 | Pass | Reject | 0x40 returned 0x00 |

On the same four non-equivalent mutants, detection changed from 2/4 in
V1 to 4/4 in the shadow evaluation. Both high-tag mutants passed the full
original gate at the baseline 290-cycle objective. The new evidence checks
successful completions in this workload. Exhaustive combinations of tag,
epoch, fault, and reset remain outside this check. The original evaluator
and release rules remain frozen.

Use the same extracted V1 directory, pristine worktree, and `out`, `rtl`
and `exp` variables from the reproduction above.

```sh
git diff --quiet HEAD -- "$rtl" || exit 1
cp "$rtl" "$out/parent.v"
trap 'cp "$out/parent.v" "$rtl"' EXIT
for name in control stride8 ignore-response-error truncate-tag clear-tag-bit6; do
    cp "$out/parent.v" "$rtl"
    case "$name" in
        control) ;;
        clear-tag-bit6) git apply "$exp/v2/$name.patch" ;;
        *) git apply "$exp/$name.patch" ;;
    esac
    python3 "$exp/v2/shadow.py" "$gate" "$out/shadow-$name" --candidate "$PWD/$rtl"
    printf '%s shadow gate exit %s\n' "$name" "$?"
done
cp "$out/parent.v" "$rtl"
trap - EXIT
```
