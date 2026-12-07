# Resident Gemma decoder command contract

Use one programmable-logic command controller for Gemma 3 270M at the pinned
model SHA-256. The first release targets one position at a time and up to
256 positions. Host software owns tokenization, weight packing, DMA allocation
and loading one token descriptor. All numeric operators, stream transfers
and cache updates in the command schedule belong to programmable logic.

| ID | Contract |
| --- | --- |
| GDEC-1 | A new epoch begins only when the command path is quiescent. Independently validate that the seven aligned model, scratch, cache and rotary arenas are contained within low DDR and are pairwise disjoint. Initialize the hardware cache epoch before admitting the first token. |
| GDEC-2 | A token descriptor carries epoch, absolute position, token ID and a gather flag. Accept only the configured epoch, the next position, and a vocabulary ID in range. Warm-up positions may omit vocabulary gather after all 18 layers have updated their caches. |
| GDEC-3 | Issue one typed operator command at a time. A command supplies sequence identity, layer, head, dimensions, up to three source addresses and one destination, logical transfer counts and the causal span. The next command may consume a destination only after the prior endpoint returned quiescent success with matching identity and counters. |
| GDEC-4 | For each layer, project Q/K/V from the learned attention-normalized residual. Normalize and rotate Q/K and scale Q. Append the single K/V head in FP16, attend causally to at most the most recent 512 positions in local layers, and use every committed position through the current token in global layers 5, 11 and 17. |
| GDEC-5 | Project attention output, apply post-attention normalization and add the prior residual. Apply FFN normalization, quantize, execute gate/up, GELU-tanh and down, apply FFN post-normalization and add that residual. The two residual slots are disjoint. The fused FFN command retires only after every internal stage and output write drains. |
| GDEC-6 | After final learned RMS normalization and quantization, the tied GGUF vocabulary engine returns the least token ID among equal maximum scores. Gather that token ID through the checked command completion. |
| GDEC-7 | A mismatching same-sequence byte, command fault or numeric fault poisons the epoch. Reject later tokens until a new cache epoch is established. A stale unrelated completion cannot authorize a memory reuse. Keep the active command and result stable through backpressure. |

The executable command image is compiled from the independently pinned tensor
directory. Its LPDDR address layout identifies separate read-only body,
vector, tied head and fused FFN weight arenas. The fused arena is a load-time
rearrangement with no arithmetic, ordered by layer as gate, up, down within
each layer. Scratch includes disjoint residual, Q/K/V, intermediate,
quantized activation, signed Q40 and head-gather slots. The 256-position RoPE
coefficient arena packs local then global tables of 128 FP32 cosine/sine
pairs for each position. Tensor movement owns the layer-specific cache map.

The command wire counts describe committed scalar bytes at each endpoint.
Physical AXI counters can include bus rounding, stride padding, and burst
responses. The endpoint adapter records both. The PFL adapter uses signed
Q40 C/DMA results, and explicit commands convert from Q40 before forwarding
the logical FP32 tensor. Those commands retain the independent native
FP32 qualification boundary.

The resident command interface is independent of Linux process state. Read
the exact model shape and completion profile before translating it into the
PFL, vector, tensor-movement, GQA and KHH endpoint interfaces. Only an
integrated end-to-end replay and the paired KV260 campaign establish model
arithmetic, operation residency and hardware token/s.
