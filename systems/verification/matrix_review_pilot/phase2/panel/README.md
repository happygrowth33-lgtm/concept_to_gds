# Second sealed RTL fault panel

This corpus holds 18 case files across two IPs. Each IP contributes six single-site functional faults drawn from four families, two new equivalent controls and its pristine RTL. Seven faulty cases use one of the new equivalent implementations as their starting point. Each case in the full manifest records its parent RTL digest, so reviewers can identify precisely the one behavioral edit. Both canonical controls intentionally repeat reference RTL from the first panel.

The corpus author worked from the pristine specifications and RTL at Git commit `2ae0d269d618183275def9bada48aa7e386b6fd6` without access to candidate policies or method results. The artifact checksums were delivered to the assessor before release of the neutral case index for evaluation. Run policies against `blind.json` first and keep the generator, witness tests and labeled manifest out of their inputs.

Each of the 12 faulty derivatives compiles and fails its own directed witness at a public port. Each of the six controls compiles and passes all six witnesses for its IP, giving 12 confirmed mismatches and 36 control passes. `witness_results.json` records all 48 simulations. These cases exercise individual reachable defects and related correct implementations. Absolute detection and false-positive rates are descriptive of this corpus.

## Reproduce

From the repository root, these commands extract the pinned input files into a new directory, rebuild all case RTL and directed tests, rerun Icarus, verify the frozen files, and compare checksums. Generation used Python 3 and Icarus 12.0.

```sh
panel="$PWD/systems/verification/matrix_review_pilot/phase2/panel"
repro_dir="$(mktemp -d)"
git archive 2ae0d269d618183275def9bada48aa7e386b6fd6 \
  designs/storage_filter/rtl/storage_filter.v designs/storage_filter/spec.md \
  designs/gemm_tile/rtl/gemm_tile.v designs/gemm_tile/spec.md | tar -x -C "$repro_dir"
python3 "$panel/build_panel.py" --source "$repro_dir" --out "$repro_dir/panel"
(cd "$panel" && shasum -a 256 -c SHA256SUMS)
cmp "$panel/SHA256SUMS" "$repro_dir/panel/SHA256SUMS"
```

The manifest SHA-256 is `c83c5095b4416a13007e2c31f9e912df5c966945dbb04b025f29269045986281`. The neutral index SHA-256 is `ffc6754c3cdd69d58af37a65097397c8191125d3b67a4c220eafa4a580b3163d` and the checksum list SHA-256 is `58c312e50825cb5d630b1208e35f31b114efd72c4cd2f23b6761d42cc50eff0e`.
