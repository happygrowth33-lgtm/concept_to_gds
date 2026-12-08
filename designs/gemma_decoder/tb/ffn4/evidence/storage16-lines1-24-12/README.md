# Fixed storage prompt on scalar img03

The selected full decoder completed 28 prompt inputs and 16 generated outputs using the frozen 24/12 AXI model. Both the DDR gather result and the MMIO return matched all 16 native A53 and Ollama IDs. The frozen vocabulary pieces for those returned IDs reproduced all 83 reference bytes. Each of the 15 decode submissions read its input from the preceding MMIO result. The executable compared the returned ID with the oracle after that result was produced. The scope of the output comparison is the winning ID at each position. [Input IDs, expected response and token pieces](request.json) · [Observed IDs, bytes and counters](result.json) · [Token loop](../../ffn_system.cpp)

| Modeled interval | Clocks |
|---|---:|
| Reset through first TOKEN submission | 1,072 |
| First TOKEN submission through first result | 114,234,320 |
| First result through final result | 110,413,290 |
| First TOKEN submission through final result | 224,647,610 |
| Reset through final result | 224,648,682 |

The run retired 23,355 descriptors, including 774 striped FFNs across 43 positions, and checked 21 watched results. The AXI sidecar records four ports for each retirement. The local address sample named decode-local.csv covers position 6, a prefill position for this storage request. The full MMIO intervals are preserved for all 43 submissions. The emulator used earliest first R at 24 decoder clocks and earliest B at 12, with both minima observed in traffic. Physical board timing and per-logit comparison are outside this evidence. [MMIO intervals](position-timing.csv) · [Selection and timing scorer](../../ffn_request_score.py)

The illegal initial token 262144 caused RTL terminal status 38 (BAD_ARGUMENT) and simulator exit 2 before TOKEN work issued. Offline mutations to the first MMIO result and the first feedback submission were both rejected. Their first failure messages are in result.json. [Illegal input events](illegal-input.csv) · [Raw diagnostic](illegal-input.err)

The same read-line, four-lane simulator as short16 executed this command with a fresh output directory. MODEL_ROM_DIR is the prepared native memory directory, FIXTURE is the frozen storage fixture, OUTPUT is its separate output directory and SIM is the bound executable. The accepted run used OS nice +20. The full runtime command uses a 400,000,000-clock guard.

```sh
cp "$ADMITTED_SOURCE_GATE_JSON" "$OUTPUT/source-gate.json"
printf '%s\n' 692b0fa99a6774530a119c5d3be207e87f4090b2 > "$OUTPUT/system-revision"
rc=0
(cd "$MODEL_ROM_DIR" && "$SIM" "$FIXTURE" normal 400000000 striped "$OUTPUT" 24 12 > "$OUTPUT/full.csv" 2> "$OUTPUT/full.err") || rc=$?
printf '%s\n' "$rc" > "$OUTPUT/full.code"
test "$rc" -eq 0 || exit "$rc"
python3 ../../ffn_request_score.py "$FIXTURE" "$OUTPUT" "$NATIVE_A53_STORAGE" "$OLLAMA_ORACLE" --mutation-controls
```

The successful exit code is stored in OUTPUT/full.code for rescoring. result.json includes the input, ROM, model, generated simulator and FFN byte-dump digests. Each compressed retained trace was decompressed and checked against its original SHA-256. The 78 simulator source entries map to 77 unique staged files. The original stage-map hash and each staged file digest are included for verification against the frozen physical archive. The model, arenas, native A53 record, FFN byte dumps, executable and vendor stage archive were checked locally. [Simulator-to-stage mapping](source-pins.json) · [Staged file digests](staged-inputs.sha256) · [Preceding short16 run](../short16-lines1-24-12/result.json)
