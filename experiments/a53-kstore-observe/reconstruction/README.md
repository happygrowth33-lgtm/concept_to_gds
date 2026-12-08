# Cross-host replay

The Antigravity cross-host audit preceded the direct A53 observation. The original `reproduce.py` and `layer14_repro.cpp` are included byte-for-byte. The Python entry point reads both private capture streams, checks the two graph tables, runs the projection model against both streams and evaluates five layer-14 recipes. A separate offline rerun reproduced the original result JSON SHA-256 `ca3f7db20f7120d72892209aa9fd7f4b4c6230f1b66e6f7d8bf83e25ac00b690`. The [direct A53 receipt](../receipt.json) tests three recipes against the newly observed K precursor and stored K.

With the original private campaign data available, install these two files into the campaign's sibling directory `build/kv260-agy-vword-audit-r34/` and run the commands below from the project root. Python 3.10+ and an arm64 C++17 compiler with NEON support are required. The loader lists every fixed input under `PINNED_SHA256`. Running the standalone audit generates a local shared object, report and manifest in its own directory.

```sh
python3 build/kv260-agy-vword-audit-r34/reproduce.py
shasum -a 256 build/kv260-agy-vword-audit-r34/result.json
```

For the compiler includes, use the exact contents of [attention_exact.h](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/42c80c7c90f174b419b6e49f0cbe74c1a02bc837/systems/ssd_npu/kv260_dma_evolve/operators/full-npu/target/rounding128/attention-exact/attention_exact.h), [expf_model.h](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/42c80c7c90f174b419b6e49f0cbe74c1a02bc837/systems/ssd_npu/kv260_dma_evolve/operators/full-npu/expf/expf_model.h) and [table.inc](https://github.com/happygrowth33-lgtm/concept_to_gds/blob/42c80c7c90f174b419b6e49f0cbe74c1a02bc837/systems/ssd_npu/kv260_dma_evolve/operators/full-npu/expf/table.inc). Place these under `build/kv260-max-campaign/full-npu/{attention-exact,expf}/` as specified by the loader. The campaign also requires the original model segment files, RoPE table, native streams and Mac SET_ROWS dumps. An additional untimed observer dump is required for the direct A53 replay. The public-only integrity check is `python3 check_receipt.py` in the parent directory.

At record 101, enabling only Q-RoPE contraction or jointly enabling denominator contraction and the alternate expf left the Mac packed result intact. Enabling only K-RoPE contraction reproduced the A53 packed result. The five-case comparison evaluates one local packed operand. The recorded count of later V differences describes their distribution under the two complete builds. Establishing individual downstream causal effects requires intervening on those states and replaying subsequent computation.
