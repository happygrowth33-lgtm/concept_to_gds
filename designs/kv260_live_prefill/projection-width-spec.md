# Runtime-width projection for the KV260 Gemma decoder

This extension reuses the KV260 image's four weight-stationary Q8_0 lanes,
result banks, and HP2 AXI reader and writer for matrices throughout the
decoder. The HP0/1 vocabulary head and the PFL control aperture, reference
clock, and reset wiring retain their existing addresses and interfaces.

| ID | Contract |
| --- | --- |
| PRG-1 | Read `0x50` for capability `0x50524701`. Register `0x54` holds the 32-bit count L of native Q8_0 blocks per tensor row. The reset value is 20. START accepts L in 1–64, R in 1–4096 output rows and B in 1–8 positions. A driver explicitly writes L on every job in a mixed-width session. Writes while busy return SLVERR. AXI-Lite admission stalls during descriptor validation. |
| PRG-2 | A Q8_0 block comprises one little-endian FP16 scale and 32 signed byte values. The activation span contains B rows, each 34L bytes followed by enough padding to align the next row to 16 bytes. The weight span starts after the activation span and contains R contiguous 34L-byte rows and only final padding to align to 16 bytes. The programmed input length must exactly match both spans. Padding values are ignored. |
| PRG-3 | A successful result is the sum of the signed per-block Q40 terms `floor(2^40 * weight_scale * activation_scale * sum(weight[i] * activation[i]))`. Each result uses the existing signed 64-bit format and fault policy. FP16 NaN, infinity, or overflow fails the command. The compact DDR layout is `int64_le[output_row][position]` and the legacy MMIO layout is unchanged. |
| PRG-4 | The parent descriptor checks and terminal write response rules apply before publishing DONE. Independently check accepted activation and weight beats against the latched geometry. Reject illegal shapes, spans, overlap, malformed bus transfers, or output count mismatches. A failed read drains outstanding responses. A following legal job may use a different L, R, and B without a global reset. |
| PRG-5 | Require the legacy fixed-width replay and consecutive mixed-width replay through the AXI-Lite and DMA top. Compare signed Q40 words with a pure host reference over direct GGUF weights. Check meaningful selector shapes, 4 KiB burst splits, odd output and input tails, hostile padding, and fail/restart. Placement and routing at 125 MHz and physical paired token/s are separate gates. |

The selected model is Gemma 3 270M, GGUF SHA-256
`e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881`.
Model weights retain their native Q8_0 byte order, shape, and original GGUF
tensor identity. The host uses a model-specific tensor directory and owns
DDR placement within Linux-coherent buffers. A row tile represents a contiguous
window of the named tensor. The image receives only validated tile spans and
dimensions.

## Decoder execution boundaries

| Stage | Execution boundary |
| --- | --- |
| Token embedding and scale | Host gathers one row from the tied embedding tensor and scales it. The vector-operation RTL will consume the same FP32 state. |
| Attention input normalization | Learned RMS normalization on the 640-element residual stream. |
| Q, K, V linear projections | Three runtime-width PFL commands, sharing the normalized, quantized 640-element activation row. |
| Q/K normalization, RoPE, cache append, grouped-query attention | Four queries share a KV head. Use layer-specific rotary/cache window rules. The FP32/FP16 attention engine consumes the post-RoPE query and K/V cache. |
| Attention output projection | Runtime-width PFL command maps the concatenated attention heads back to width 640. Apply attention post-norm and add the saved residual. |
| Feed-forward gate, up and down | Runtime-width PFL computes gate and up. The vector FFN handles GELU-tanh, elementwise multiplication and native Q8_0 requantization before the down projection. Apply FFN post-norm and add the saved residual. |
| Final normalization, vocabulary projection, greedy selection | After all configured blocks, final learned RMS normalization precedes the existing KHH1 vocabulary head. Use the frozen native run for token IDs and end-to-end metrics. |

The Q40 contract fixes integer output interpretation. Convert to FP32 at a
cross-engine boundary and evaluate native software parity independently.
A validated projection command advances only after a full Q40 return and the
completion status. During initial CPU-orchestrated bring-up the host owns
nonlinear and cache dependencies and submits ordered projection jobs. Integrated
attention, vector arithmetic, KV ownership, and whole-model acceleration need
their own exact replay and hardware evidence.

## Qualification

The pinned projection replay uses the runtime capture's native Q8_0 inputs
and reads weight rows directly from the pinned GGUF. The capture supplies
independent native FP32 outputs. The fixture derives exact signed Q40 using
rational arithmetic and verifies that the CPU output is inside a conservative
FP32 bound over the same dot product.

```sh
BUILD=/absolute/path/to/new/projection-width \
  designs/kv260_live_prefill/tb/check_projection_width.sh \
  /path/to/model.gguf /path/to/tensor-manifest.json /path/to/short.index.json
```

The tensor manifest maps IDs to GGUF byte offsets. The capture index identifies
the native Q8 inputs and CPU outputs in a sibling binary. The default run
checks the last three contiguous rows of every projection tensor across
18 layers in 6-position prefill and 1-position decode. Four additional jobs
exercise 1, 31, 33 and 63 blocks with hostile padding and 3-position batches.
Use `--full-example` for full-size examples at all three model widths.
