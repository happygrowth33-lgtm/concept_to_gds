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
```
