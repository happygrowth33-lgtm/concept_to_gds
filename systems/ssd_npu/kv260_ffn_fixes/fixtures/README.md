# FFN prefill fixtures for fix3

Producer-owned handoff. Use the storage-prompt step-0 prefill capture for Gemma 3 270M Q8_0, layer 0. Each position has the same 640 activation values for the gate and up paths. All 28 positions include BOS at position zero.

- activations.q8 is 28 contiguous 680-byte rows; each row contains 20 blocks of little-endian binary16 scale followed by 32 signed Q8 bytes. When a stream needs 43 beats append 8 zero padding bytes per activation.
- weights.q8 is the native GGUF bytes for 2048 gate rows, then 2048 up rows; each 680 bytes.
- expected.q40le is a signed little-endian int64 matrix [28,4096] in position-major order; global IDs 0–2047 select gate, 2048–4095 select up. Q40 score equals the sum of 20 exact signed block dot × scale products, individually rounded toward minus infinity to Q40.
- input.f32le and native.f32le contain the independent native float input/output for comparison; the native FP32 output uses the compiled Arm arithmetic order. Exact Q40 scores and FP32 values have distinct representations.
- manifest.json contains source digests, formats, prompt ID sequence, output shapes and a per-position check. Use build.py to regenerate in a new output directory. Load individual position p via payload[p*row_bytes:(p+1)*row_bytes]. Use the first 8 positions for the primary comparison or all 28 for a full sweep.

From this directory on the capture host, use the authenticated inputs and compare the regenerated manifest. NumPy is required.

```sh
replay_dir="$(mktemp -d)"
/usr/bin/python3 build.py ../../../kv260-gemma-board/build/local/model.gguf \
    ../../../claude-kv260-compute/capture-data/storage.bin \
    ../../../claude-kv260-compute/capture-data/storage.json "$replay_dir"
cmp manifest.json "$replay_dir/manifest.json"
```

The native capture was generated on the host with the pinned Armv8-A nonfused llama.cpp decode graph. The Q40 output is an independently calculated integer oracle. These fixtures cover the two input projections; they do not exercise activation gating, the down projection, DRAM transport or board speed.
