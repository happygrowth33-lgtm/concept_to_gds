# PFL1 board qualification vectors

The real fixture contains eight captured prefill positions from the NAND
storage prompt on layer 0 of Gemma 3 270M Q8_0. The compact projection
contains one gate row (0) and two up rows (0 and 1). Each expected result
is the sum over 20 separately floored exact dyadic block products at Q40.
The generator checks each value against the independent frozen full-projection
oracle. It validates the source model, native float capture and prompt IDs by
SHA-256, requantizes the actual captured activation and takes each weight row
directly from the GGUF. The directed fixture additionally exercises signed
extrema and a negative subunit scaled product whose Q40 floor is -1.

| Case | Batch | Rows | Input bytes | Expected bytes |
| --- | ---: | ---: | ---: | ---: |
| real | 8 | 3 | 7552 | 192 |
| directed | 1 | 3 | 2736 | 24 |

For each case, validate SHA256SUMS and copy input.bin into the driver buffer
at offset 0. Request all rows and tokens, starting at zero. Compare the compact
output byte-for-byte to expected.bin, with offset 8 × (row × batch + token).
The last eight bytes of each activation slot and the final eight DMA alignment
bytes are zero. File generation and oracle agreement are host checks. Record
the actual FPGA status, counters and readback separately.

Regenerate from the primary checkout with Python 3.11 or later.

```sh
q=build/kv260-gemma-live-ffn/qualification
python3 "$q/generate.py" build/kv260-max-campaign/ffn-fixes/fixtures \
  build/kv260-gemma-board/build/local/model.gguf \
  build/claude-kv260-compute/capture-data/storage.bin \
  build/claude-kv260-compute/capture-data/storage.json "$q"
(cd "$q/real" && shasum -a 256 -c SHA256SUMS)
(cd "$q/directed" && shasum -a 256 -c SHA256SUMS)
```
