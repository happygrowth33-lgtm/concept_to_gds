# Operator experiments before full-system integration

| Operator | Measured scope | Source and decision |
|---|---|---|
| Streaming RMSNorm, RoPE, residual add, embedding scale and Q scale | RTL simulation on real first-decode activations of short and storage requests across 18 layers, including upstream/downstream stalls | Local source `bde9d92983c7a415bbe5fd8689a3b4ce18b7c4f5`. Check the [per-operation exact results and resource mapping](vector-ops.json). Integration and board timing remain open. |
| Grouped-query attention, first serial version | 1,008 layer/position cases, 1,032,192 values versus reference. Decode cases all bit-equal. Two prefill values exceeded the fixed numerical tolerance; largest absolute error 0.00003409292549. | Local source `13da1f565e9ca01ab793efca18eb3ad85d019d26`. This version fails the numeric gate. Retain it for comparison with later candidates. [Complete scalar error summary](gqa-first.json). |
| One-token gate/up, GELU and down projection | Fused FFN design source `7c49b725bab3100d739e82dfaf5a2ec5e94867ba`. Its compact-ROM successor at `4f035d409` has its own mapping. | The [Claude engineering receipt](../peers/claude-fused.json) counts one provider iteration. Complete integrated token rate and device utilization require the top-level image and board trace. |

These isolated evaluations cover different tensor boundaries and use different source references. Their operation counts, timing, or resource estimates cannot be aggregated into a physical Gemma token rate.
