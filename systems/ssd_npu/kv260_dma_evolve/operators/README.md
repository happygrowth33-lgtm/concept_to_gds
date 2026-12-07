# Operator experiments before full-system integration

| Operator | Measured scope | Source and decision |
|---|---|---|
| Streaming RMSNorm, RoPE, residual add, embedding scale and Q scale | RTL simulation on real first-decode activations of short and storage requests across 18 layers, including upstream/downstream stalls | Local source `bde9d92983c7a415bbe5fd8689a3b4ce18b7c4f5`. Check the [per-operation exact results and resource mapping](vector-ops.json). Integration and board timing remain open. |
| Grouped-query attention, first serial version | 1,008 layer/position cases, 1,032,192 values versus reference. Decode cases all bit-equal. Two prefill values exceeded the fixed numerical tolerance; largest absolute error 0.00003409292549. | Local source `13da1f565e9ca01ab793efca18eb3ad85d019d26`. This version fails the numeric gate. Retain it for comparison with later candidates. [Complete scalar error summary](gqa-first.json). |
| One-token gate/up, GELU and down projection | Fused FFN design source `7c49b725bab3100d739e82dfaf5a2ec5e94867ba`. Its compact-ROM successor at `4f035d409` has its own mapping. | The [Claude engineering receipt](../peers/claude-fused.json) counts one provider iteration. Complete integrated token rate and device utilization require the top-level image and board trace. |

These isolated evaluations cover different tensor boundaries and use different source references. Their operation counts, timing, or resource estimates cannot be aggregated into a physical Gemma token rate.

### Grouped Q/K/V and multi-layer runtime

Runtime candidate `241c722aff7c36df6baec5e341cd80a3c33f8e46` adds grouped Q/K/V to Gen2 `c9e67194ca643f0ce190de332088387fd52e2093`. Its three Linux ARM runtime libraries are archived together with SHA-256 `7d49c660341e9144ffa4f9abd6b23a41a773a2710a27e63990061534ace891a1`. The ARM converter checked 1,033,632 integer-oracle words and 315,392 real saved scores across two modes. A 19-position software-model trial qualified 54 Q/K/V tile commands, 525,312 rows, all 16 generated token IDs and delivered bytes. Exact physical outputs and speed require a new hardware acquisition. [Converter check](elf-converter.json) · [Software-model holdout](holdout.json).
