# Resident Gemma runtime, four-port in-place FFN package (`gde1-ffn4`)

This package drives the resident decoder whose feed-forward command reads gate, up and down directly from the projection arena over the four shared HP ports. It is pinned to hardware source `692b0fa99a6774530a119c5d3be207e87f4090b2`, command ROM `c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4` and geometry digest `482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc`. `profile.json` is the single source for all three.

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

## R25 physical release

Version 4 binds the four-lane counter-scheduled attention and two-line HP0 transport RTL at the full decoder commit, the physical build commit and the complete frozen input archive into the geometry digest. The source archive includes the Vivado Tcl, board wrapper, generated GQA sources, compact GELU ROMs and the 546-word command deck. The release bridge checks the directly compiled RTL against Git and regenerates the namespaced GQA modules and includes from the hardware commit. Packages v2 and v3 share the descriptor ROM, arena lengths, kernel ABI 2 and identity CSRs. Production inspection runs Icarus Verilog on the board wrapper’s actual READ_LINES parameter chain and both SHA-pinned protocol benches. The new geometry and image bindings distinguish these builds. PC 0 executes cache-begin opcode 1. The scheduled mask is `0x35f3e`, the connected CSR mask is `0x35ffe`, and the immutable arena mask is `0x4e`.

Run the commands below in `experiments/kv260-full-runtime/resident4` of this integration checkout. The physical controller verifies its frozen archive and captures the origin manifest from the M4 job independently of the bulk artifact copy. Wait for its single successful FINISH and final PACKAGED-UNQUALIFIED line.

```sh
CAMPAIGN=$(cd ../../../.. && pwd)
PATHS=$CAMPAIGN/physical/resident-ffn4-rope-m4-img03.paths.json
export GD4_STAGE_ARCHIVE=$CAMPAIGN/physical/resident-ffn4-rope-m4-img03-stage.tar
export GD4_PHYSICAL_RUN=$CAMPAIGN/physical/resident-ffn4-rope-m4-img03
python3 bind_image.py inspect --paths "$PATHS" --out "$GD4_PHYSICAL_RUN/review.json"
```

An independent reviewer compares the originating job, binary and report hashes with this receipt. Approval is an explicit maintained source change. Save the exact reviewed bytes as `release/qualified/<receipt SHA-256>.json`. Add one entry to `release-allowlist.json` with `built_by`, `verified_by`, `verification_evidence` (that relative path), `verification_evidence_sha256`, `hardware_source_commit` (merged RTL), `rom_sha256`, `geometry_sha256`, and the programmed `bitstream_sha256` and `bitstream_bytes` from `payload.bitstream_bin_*`. Both generation and packaging repeat the full production gate and compare the resulting receipt byte for byte. This checkout ships zero approved entries.

```sh
python3 generate.py && python3 generate.py --check
PKG=$CAMPAIGN/ffn4-r25-reviewed
ARM_BASE=$CAMPAIGN/ffn4-runtime-data/package/gde1-ffn4-arm-runtime.tgz
mkdir -p "$CAMPAIGN/ffn4-r25-inputs"
tar -xOf "$ARM_BASE" libresident.so >"$CAMPAIGN/ffn4-r25-inputs/libresident.so"
python3 bind_image.py package --paths "$PATHS" --out "$PKG" \
    --library "$CAMPAIGN/ffn4-r25-inputs/libresident.so" --companions "$ARM_BASE"
(cd "$PKG" && sha256sum -c SHA256SUMS)
```

The production application directory is `kv260-gemma-resident-ffn4-m4-rl1/`. Its DTBO names the matching firmware file and the three identity properties. `runtime.tgz`, `driver-source.tgz`, `runtime-receipt.json` and `physical-receipt.json` sit beside it. The board owner receives these files and the independently transferred digest of `SHA256SUMS`. Build the module from this reviewed driver archive against the exact target kernel headers. Before changing firmware the launcher checks its kernel vermagic, geometry and approved image digest.

```sh
# On the target in the reviewed package, before programming.
printf '%s  SHA256SUMS\n' "$REVIEWED_PACKAGE_SHA" | sha256sum -c -
sha256sum -c SHA256SUMS
mkdir driver runtime
tar -xf driver-source.tgz -C driver
tar -xf runtime.tgz -C runtime
nice -n 19 make -j1 -C "/lib/modules/$(uname -r)/build" M="$PWD/driver" W=1 modules
(cd runtime && sha256sum -c SHA256SUMS)
```

The board-owner deployment wrapper owns image installation, the exclusive board lock, module loading, quiescence and rollback. It uses `xmutil loadapp kv260-gemma-resident-ffn4-m4-rl1` and the reviewed `gde1_ffn4.ko`. The board assembly, rollback drill and measured launch commands are in [board/README.md](board/README.md). A private v4 arena manifest can reuse the four verified files in place. Per-request trace, output tokens and measured board timing remain pending until that independent trial.

For a local integration test with the frozen inputs and synthetic physical outputs, run:

```sh
python3 test_binding.py --archive "$GD4_STAGE_ARCHIVE" --input-bundle "$ARM_BASE" \
    --refused-archive "$CAMPAIGN/physical/resident-ffn4-rope-img01-stage.tar" \
    --refused-archive "$CAMPAIGN/physical/resident-ffn4-rope-m4-img01-stage.tar" \
    --refused-archive "$CAMPAIGN/physical/resident-ffn4-rope-m4-img02-stage.tar" \
    --out "$CAMPAIGN/ffn4-r25-fixture-new"
```

Fixture output has a disabled decoder overlay, an empty driver release table and zero programming images. The regression swaps a complete internally consistent pair of bitstreams, alters raw reports, mutates source lineage and substitutes the RoPE RTL. Each mutation must fail. The source-run and release decisions assume the physical owner controls the build host and an independent reviewer controls the tracked allowlist.
