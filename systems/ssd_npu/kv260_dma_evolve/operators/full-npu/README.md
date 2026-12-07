# Local design studies and target numerical checks

The source and scalar summaries below preserve earlier engineering hypotheses. The roofline and desktop native replay were produced off-board. Formal properties, standalone mathematical probes and machine-code compatibility have different acceptance scopes.

| Evidence | Supported conclusion |
|---|---|
| [Exact CPU operator replay](exact/README.md) and [attention fixture generator](attention-exact/README.md) | Desktop simulation and arithmetic diagnostics with pinned artifacts. The Apple dense-attention result is a diagnostic comparator. ARM production execution selects auto Flash for these requests. |
| [Cortex-A53 expf probe](target/expf/board.log), [GELU table](target/gelu/result.json), [RoPE generation](target/rope/board.log) | Independently collected Linux target evidence for the stated domains and pinned software variants. The exponential domain and operation order matter. |
| [Native A53 rounding receipt](target/rounding/README.md) | On the board's KHH1 libraries, 7,036,544 words of one short 8-token run are bit-equal with fused RoPE candidate 1 and fused denominator candidate 1. The unfused recipes that pass on the Apple contraction-off reference fail there. One prompt, CPU only, no timing. |
| [Original roofline](roofline/README.md) and [calibrated system report](../../roofline/README.md) | The early model supplies hypotheses and a repeatable method. Physical four-port measurements apply only to the implemented vocabulary-head scan. |
| [First GQA RTL error summary](../gqa-first.json) | Bit equality of the combined attention RTL against production A53 auto Flash remains open. Agreement of the CPU model or individual functions cannot qualify top-level RTL or delivered tokens. |

Local fixture binaries, model weights, native executables and full build logs are excluded. Source, acquisition commands, fixture input checksums and aggregate output provide reproduction with independently supplied model inputs.

The [2,048-position target table comparison](target/tables2048/comparison.json) records generated versus actually initialized GGML bytes and compares full-length RoPE against the Mac reference. The generator's GELU table differs on 2,045 entries, including one non-NaN input. The integrated runtime must identify the initialized library table by its own SHA. Matching the first 256 RoPE positions alone cannot qualify the full range.
