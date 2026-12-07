# Resident Gemma runtime

The finite application takes a UTF-8 prompt and produces up to the requested number of greedy tokens. It accepts the pinned Gemma 3 270M Q8_0 checkpoint. Native reference mode runs llama.cpp on the CPU. Descriptor-model mode also walks the pinned ROM for each prompt and feedback command. Its numerical results come from the same CPU model. Physical mode uses the vocabulary-only library for tokenization and output pieces and submits all math through the GDE1 kernel interface. Each JSONL command records its execution boundary. The output reports both cold process/service latency and incremental token timing.

The archive supplies the AArch64 library, companion llama/ggml DSOs, runtime and the native all-engine context-2048 ROM. Unpack in an empty directory and verify its digest against the deployment receipt. These commands use Python 3.10+ and your private local checkpoint. A fresh trace file is required for every invocation.

```sh
sha256sum -c SHA256SUMS
export LD_LIBRARY_PATH="$PWD"
python3 runtime.py --backend descriptor-model --deck deck.json --library ./libresident.so \
  --model "$MODEL" --prompt "The capital of France is" --max-tokens 16 --trace native-descriptors.jsonl
python3 runtime.py --backend physical --deck deck.json --arenas "$PRIVATE_ARENAS_JSON" --epoch 1 \
  --library ./libresident.so --model "$MODEL" --prompt "The capital of France is" --max-tokens 16 --trace physical.jsonl
```

The current firmware release table is empty. The driver also verifies the elaborated operation mask, source ROM profile, fresh arena digests, real completion counters and drained/published fence. The loader must establish that the image actually programmed is the image identified by the immutable overlay before a release hash is admitted. GDE1 is a separate device from the current KHH/PFL hybrid. Upgrading the physical model profile, replacing QoR thresholds or accepting new firmware requires new evidence.

From the full-runtime checkout, first run the parent GGUF packer to create private segments then run `python3 resident/pack_arenas.py SEGMENT_DIR BOARD_TABLE_DIR PRIVATE_DIR`. The output JSON references local files; regenerate on deployment or relocate the private sources in that JSON. Lengths and digests remain fixed. The device reserves 473,033,216 bytes, including mutable KV/scratch and a second raw layout of the fused feed-forward weights. Host staging uploads 364,415,488 bytes. The initialized GELU table is bound by release provenance and is compiled into hardware.

The two frozen model fixtures delivered all 16 expected token IDs and matching decoded bytes. The same transcripts replayed through the actual SystemVerilog scheduler with arithmetic results supplied from the independent native oracle. See `software-replay.json`, `rtl-short.json`, `rtl-storage.json` and `driver/evidence/`. The evidence covers controller handshaking and pinned software mathematics. Physical execution of the full combined model awaits a qualified image and a board run. Existing native-hybrid model throughput has a different boundary.

The native 546-entry program at hardware source `d2d2de6206ab0c80317859ce0086b3d8084c4f0b` has profile `0x01080007` and mask `0x00035ffe`. It retires 542 operations for a warm-up and 545 for a gathered token. The previous Q40 637-entry deck remains available for source-pinned software and controller replay only. The Linux production path admits only the native profile.
