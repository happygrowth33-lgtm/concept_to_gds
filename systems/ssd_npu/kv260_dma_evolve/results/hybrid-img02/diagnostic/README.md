# Which IMG02 arithmetic path changed the held-out token?

Only the arm that used **both physical body paths** changed generated token 8 from **506 to 496**. All four arms used the same hybrid IMG02 bitstream, 19-token prompt and per-call weight mode. Each produced 16 output tokens. The original trial remains rejected before performance scoring. The starter overlay was restored and all three candidate drivers and devices were absent after the diagnostic. [Physical diagnostic receipt](heldout-diag02.json)

| Physical body projections | Physical / native matrix calls including warm-up | Token 8 | Signed score margin for 506 over 496 (logits) | Delivered bytes vs fixed oracle |
|---|---:|---:|---:|---|
| None | 0 / 2,142 | 506 | +0.05192 | Exact |
| Multiple positions only | 123 / 2,019 | 506 | +0.00530 | Exact |
| Single position only | 2,019 / 123 | 506 | +0.03834 | Exact |
| Both | 2,142 / 0 | 496 | −0.03453 | Diverged |

The margin is the observed signed difference in the two integer hardware scores divided by 2⁴⁰. At token 8 the multiple-position arm's gap (5,823,154,848) fell below twice the certificate radius (7,750,421,608). The head returned its −1 sentinel and the native full-head fallback delivered 506. The other three arms certified the reported decisions.

Claude's host implementation independently reproduced the sufficient arithmetic change for this case. The hybrid scales an exact integer Q40 dot-product sum. The A53 kernel rounds intermediate float32 values in its lane accumulation order. The original five full-body requests across short, storage and held-out produced **80/80** matching generated decisions, both top IDs and integer scores included. In the four-arm rerun, all **68/68** top-two ID/score comparisons (including four warm-ups) and **64/64** delivered tokens matched each arm's board result. The probe did not model certificate radii. Four of **8,568** projection-input fingerprints differed. Each next recorded projection input matched again, and the source of those four differences remains unresolved. [Claude’s original four-arm comparison](DIAG02.md) · [Independent count and mismatch rows](audit.json)

**Software exact mode** replaced 2,016 block projections on the held-out path and matched **4,144,896/4,144,896** baseline projection values. All 16 generated decisions and recorded scores matched the native software run. The separate full-resident img03 scalar held-out RTL replay was queued behind the joined simulation at this archive cutoff. Its held-out result and board performance remain open. [Resident short and storage simulation scope](../../README.md)

## Provenance and replay

The physical receipt is byte-identical to the one at source commit `50530b5be424abf2c23a3e523d8a0faa7d85d25b`. The Claude report is preserved verbatim. Its general statement about projection-input agreement is qualified by its own four enumerated differences and the independent counts above. Two later producer files, `summary.json` and `summary.py`, have different hashes from the versions bound by the frozen physical receipt. The verifier pins their later bytes separately and checks each original decision directly against the raw board and host records. [File digests](SHA256SUMS)

With the original local records, run from this directory:

```sh
shasum -a 256 -c SHA256SUMS
python3 verify.py /path/to/hybrid-img02-launch /path/to/holdout-q40 | diff - audit.json
```

The public receipt supplies per-arm counts, margins, binding hashes and rollback evidence. The verifier reads the private inputs locally and emits counts and row indices.
