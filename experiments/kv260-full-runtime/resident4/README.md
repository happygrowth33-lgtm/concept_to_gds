# Resident Gemma runtime, four-port in-place FFN package (`gde1-ffn4`)

This package drives the resident decoder whose feed-forward command reads gate, up and down directly from the projection arena over the four shared HP ports. It is pinned to hardware source `361f3f673f42620a0be78776921d2fc57393ff0e`, command ROM `c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4` and geometry digest `6b2e86f054120c85dc7f04e8c508eebe3802088d8853476832a671c04327da9e`. `profile.json` is the single source for all three.

**No bitstream is released. `release-allowlist.json` is empty, so the driver refuses LOAD, BEGIN and TOKEN on every board.** Nothing in this package has executed on an FPGA.

## Why this is a separate package

The earlier `resident` package (HP2 fused FFN) and this one report the same values through every identity CSR: device ID `0x47444501`, profile `0x01080007`, operation mask `0x00035ffe`, 542 and 545 retirements, and the sizes of arenas four to six. The control RTL is the same file in both. They differ only in the ROM, in arena seven and in the bitstream:

| | `resident` (HP2 fused FFN) | `gde1-ffn4` (this package) |
| --- | --- | --- |
| ROM SHA-256 | `c71d2582…dbdf9` | `c5d443cf…450a4` |
| FFN weight source | region seven, a 75,202,560-byte second copy | region one, read in place |
| Arena seven | 75,202,560 bytes, loaded and hashed | 16 reserved bytes, kernel-zeroed, never loaded |
| Host-staged bytes | 364,415,488 | 289,212,928 |
| Reserved bytes (page-rounded) | 473,034,752 | 397,836,288 |
| DT compatible | `nexus,kv260-gemma-decoder-1.0` | `nexus,kv260-gemma-decoder-ffn4-1.0` |
| Device node | `/dev/kv260-gemma-decoder` | `/dev/kv260-gemma-decoder-ffn4` |
| Kernel ABI | 1, ioctls `'G'` 0x20–0x24 | 2, ioctls `'G'` 0x40–0x44 |

Pairing the wrong halves is dangerous in one direction: this driver reserves one page for arena seven, and the HP2 ROM would read 75 MB past it. So no shared value is accepted as identity:

- The runtime admits only the pinned ROM digest and refuses both HP2 ROM digests by name. It also checks the kernel's reported geometry and ROM digests against its own.
- The driver approves an image only when the overlay carries `nexus,bitstream-sha256` (listed in `release.h`), `nexus,rom-sha256` and `nexus,geometry-sha256`, all three matching. An HP2 overlay has only the first.
- The two kernel interfaces share no node, compatible string, ABI number, ioctl number or INFO size.
- The `resident` package is unchanged; `test_runtime.py` checks its files against its own receipts.

The driver cannot read FPGA configuration memory. Approval rests on a trusted loader that programs the image named by the overlay. See "Open gaps".

## Use

Requires Python 3.10+ and the pinned Gemma 3 270M Q8_0 checkpoint. A fresh trace file is required for every invocation.

```sh
sha256sum -c SHA256SUMS
export LD_LIBRARY_PATH="$PWD"
python3 runtime.py --backend descriptor-model --deck deck.json --library ./libresident.so \
  --model "$MODEL" --prompt "The capital of France is" --max-tokens 16 --trace descriptors.jsonl
python3 runtime.py --backend physical --deck deck.json --arenas "$PRIVATE/arenas.json" --epoch 1 \
  --library ./libresident.so --model "$MODEL" --prompt "The capital of France is" --max-tokens 16 --trace physical.jsonl
```

`native-reference` and `descriptor-model` compute on the CPU and are labelled so in every record. `physical` opens the vocabulary only, with no llama context, and sends all arithmetic through the kernel interface. If the device is absent, unreleased, mismatched or faults mid-request, the request ends with a `failed` record and no result object. There is no CPU substitute and no retry.

Build the private arena manifest from the full-runtime checkout. Run the parent GGUF packer first, then:

```sh
python3 resident4/pack_arenas.py SEGMENT_DIR BOARD_TABLE_DIR PRIVATE_DIR
```

It binds `projections.bin`, `vectors.bin`, `head.bin` and a generated `rope.bin` to the pinned digests and writes `PRIVATE_DIR/arenas.json`. It builds no fused copy and refuses a directory that contains one. Lengths and digests are fixed; the JSON holds local paths, so regenerate it on the target.

## Binding a bitstream

Do this only for a real, complete image of the pinned hardware source.

1. Someone other than the builder verifies the actual bitstream file: its SHA-256 and size, that it was built from `361f3f6…` with ROM `c5d443cf…`, and its timing and routing reports.
2. Add one entry to `release-allowlist.json` with every field `generate.py` requires, including the verification evidence path and digest. `generate.py` rejects an entry whose verifier equals its builder, or whose ROM, source commit or geometry differs from `profile.json`.
3. Run `python3 generate.py`, rebuild the module, and ship an overlay that carries the three digests.

A changed ROM, arena table or hardware commit is a new package version with a new geometry digest, not a new allowlist entry.

## Open gaps

- No four-port bitstream exists. Physical MMIO, DMA, timing and inference are untested.
- The CSRs expose nothing that separates this image from the HP2 one. A geometry or ROM digest register in the control block would turn the overlay claim into a measured check. That is a hardware change and needs a new ROM pin.
- The overlay and loader for the `-ffn4-1.0` compatible string do not exist yet.
- Contiguous memory for the exact seven-arena plan has not been measured on the board. See `evidence/cma.json` and `cma_plan_probe.c`.
