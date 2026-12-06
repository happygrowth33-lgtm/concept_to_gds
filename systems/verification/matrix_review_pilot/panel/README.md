# Independent held-out RTL fault panel

The panel contains 22 RTL files, 11 each for `storage_filter` and `gemm_tile`. Each IP has eight single-site faults in four manually chosen families, the pristine design, and two syntactically distinct but functionally equivalent controls. The six controls support counting false-positive observations on these examples. The controls and handpicked faults are related variants of two small designs, so their results cannot estimate a production defect rate or population-level false-positive rate.

The only design inputs to panel construction were the two pristine RTL files and their specifications at Git commit `2ae0d269d618183275def9bada48aa7e386b6fd6`. The corpus author did not inspect candidate policies or results. The full manifest and neutral index were frozen and their SHA-256 hashes were delivered to the assessor before evaluation. Use `blind.json` for the run. Join predictions to labels by ID in `manifest.json` after the predictions are recorded.

Each fault is distinguishable at public ports in an Icarus simulation. One short targeted program is attached to each fault, including an accumulator-width example requiring 521 data beats. The expected values come from the signed arithmetic, stream ordering, or reset behavior in the specification. Each fault must compile and reach its named witness assertion. Each of the three controls per IP must compile and pass that IP's eight witnesses. The resulting 16 observable mismatches and 48 control passes are in `witness_results.json`. These outcomes establish labels. Witnesses and labels are private evaluation inputs and must stay out of candidate benches.

The storage controls expand two's complement negation into invert-and-add and rewrite the inclusive threshold comparison as the complement of greater-than. The GEMM controls rewrite a two-bit comparison with three as reduction AND and replace explicit sign extension with signed assignment. These identities preserve the original arithmetic and framing on defined inputs. The control simulations are bounded directed checks.

## Reproduce

Use Python 3, Git, Icarus Verilog and vvp. Generation was checked with Icarus 12.0. From the repository root, the following commands reconstruct the corpus into a new temporary directory, verify every file in the frozen list, and compare all regenerated hashes.

```sh
panel="$PWD/systems/verification/matrix_review_pilot/panel"
repro_dir="$(mktemp -d)"
python3 "$panel/build_panel.py" --source "$PWD" --out "$repro_dir/panel"
(cd "$panel" && shasum -a 256 -c SHA256SUMS)
cmp "$panel/SHA256SUMS" "$repro_dir/panel/SHA256SUMS"
```

The frozen manifest has SHA-256 `2cbaaffa3d0f5bc90e77d3f0ec0ff36867698bec19ff733b62a46b4e963b51a2`. The neutral index has SHA-256 `44bdc013cef3e5ff4a24a862f47091532ca400f045080731d472f595c1ececa5` and the complete checksum list has SHA-256 `4b22dd5b4a3c65d026e647fdba5ac13b10c9af2e7cefb3c1dd96b3b32e38c741`.
