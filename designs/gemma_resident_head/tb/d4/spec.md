# Scalar img03 resident op17 replay

R32-1 exercises the four physical input ports of the single-clock img03 head using its archived source and compact GELU tables. Use each available native A53 FFN input, all three actual matrix addresses, exact gate/up/down float words, hidden Q8 bytes and dense result. Include the original head and hold the two-cycle legality version constant for the four D4 ablations.

R32-2 models each accepted AR with first R eligible 24 clocks later, subsequent beats eligible on consecutive clocks, and B eligible 12 clocks after both AW and final W. Apply a second deterministic hostile channel pattern. Require correct retirement, complete per-shard reads, exact writes, matched B responses, stable held transfers, red zones and fault recovery. Record transfer XORs, cycles and byte counts. The clock represented is the single simulated head clock. Device timing awaits routing.

R32-3 exercises all 18 captured layers in decode and all available prefill slots. The A53 trace retains only the final prompt slot for layer 17 FFN. Its sole captured prefill index is zero. Quantify only the commands actually executed.

## Reproduction

Run from the project root with a fresh private output directory. The trace inputs contain model data and native activations. The CSVs and summary contain aggregate metrics and checksums.

```bash
D="$PWD/build/kv260-gemma-dma-evolve"
T="$D/r32-op17-variants/designs/gemma_resident_head/tb/d4"
F="$D/fused-ffn-board-replay"
nice -n 10 python3 "$T/run.py" "$D/r32-op17-replay-new" \
  "$D/physical/resident-ffn4-rope-m4-img03-stage" \
  "$PWD/build/kv260-max-campaign/full-npu" \
  "$PWD/build/kv260-gemma-board/build/local/model.gguf" \
  "$PWD/build/kv260-attention-area-candidate/runs/manifests/tensor-manifest.json" \
  "$D/full-runtime-data/segments/projections.bin" "$F/short.index.json" "$F/short.proj.bin" \
  "$D/board/gelu/target.bin"
```

The scorer expands every reachable positive and negative compact GELU entry and compares it to the archived 65,536-word A53 table. It computes expected little-endian read XORs from each layer's independent GGUF-verified matrix shards and the A53 activation. It computes expected write XOR from the native dense output. Every port must receive its full quarter of each matrix. Every gate, up and down row, hidden block and final byte must match. The good command follows injected malformed descriptor, SLVERR on activation/gate/up/down reads, SLVERR on the first B and a GEGLU scale overflow on the same reset instance.

Hostile AXI windows are deterministic. Port p accepts AR when (cycle + 13p) mod 47 is at least 23. A new R is eligible when (cycle + 7p) mod 61 is at least 25. AW accepts 3/43 clocks, W accepts 8/29 and a new B is eligible 4/31. A stalled valid stays asserted. Every case holds retirement ready low for three more clocks. Reported cycles extend from the edge accepting the command to the first observation of retire valid, excluding that terminal hold.
