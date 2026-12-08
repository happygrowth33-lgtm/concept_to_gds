# First-layer scalar RoPE timing-repair replay

The selected R2 scalar executes the original BEGIN and TOKEN through PC32. The independent native verifier reconstructs the values of 32 output blocks, including A53 Q/K/V/O and FFN down and the float32 rotary, normalization and residual operations. Every word, address and strobe must also match the captured scalar bus writes. The verifier requires four-port traffic and the op ledger through the real quiescent PC32 retirement. Both historical scalar traces are read from disk.

The compact package contains source, hashes and aggregate results. Reproduction requires the authorized private inputs, immutable build layout, Apple ARM64 host and the same Verilator toolchain. Set ROOT to the shared repository, FROZEN_VECTOR to the committed candidate source and OUTPUT to a fresh absolute build directory. Run the following in sequence from this experiment's directory.

```sh
python3 -B replay.py baseline "$ROOT" "$OUTPUT"
python3 -B replay.py build "$ROOT" "$OUTPUT" "$FROZEN_VECTOR"
python3 -B replay.py run "$ROOT" "$OUTPUT"
python3 -B replay.py score "$ROOT" "$OUTPUT"
```

The candidate simulates at most 400,000 system clocks and the launcher terminates the bounded process group after 32 wall seconds. A generous wall limit protects the host slot during contention. The single simulation ends before PC33. Application token generation, later positions and post-route timing require their own evidence.
