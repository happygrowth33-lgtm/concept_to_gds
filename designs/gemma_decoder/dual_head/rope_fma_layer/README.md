# First-layer scalar RoPE timing-repair replay

The frozen repair at `13f46ed0` passed one complete layer on the original short prompt's first token. The scalar hardware retired BEGIN and 32 operators. All 53,664 output bytes matched the independent native oracle and the captured scalar AXI payloads, addresses and strobes. All 132 per-port traffic rows matched. The observed FFN activation and result also matched bit for bit.

| System-clock interval | Frozen scalar R2 | RoPE repair | Difference |
|---|---:|---:|---:|
| Each op8 at PCs 9, 12, 15, 18 and 21 | 2,709 | 3,288 | +579 |
| Other 28 descriptor intervals combined | 206,664 | 206,664 | 0 |
| All 33 issue-to-retire intervals | 220,209 | 223,104 | +2,895 (1.31%) |
| Harness clock zero through PC32 retirement | 221,353 | 224,248 | +2,895 (1.31%) |

One candidate simulation took 4.44 wall seconds. The optional slot ended at 07:43:59 UTC on December 8. The existing Tier1/scalar queue resumed under its original PID and started its real short2 request. The selected token uses rotary position zero. Nonzero positions, complete requests and achieved post-route clock frequency need separate evidence. [Measured per-PC results](result.json) and [binary, raw-data and release hashes](receipt.json).


The selected R2 scalar executes the original BEGIN and TOKEN through PC32. The independent native verifier reconstructs the values of 32 output blocks, including A53 Q/K/V/O and FFN down and the float32 rotary, normalization and residual operations. Every word, address and strobe must also match the captured scalar bus writes. The verifier requires four-port traffic and the op ledger through the real quiescent PC32 retirement. Both historical scalar traces are read from disk.

The compact package contains source, hashes and aggregate results. Reproduction requires the authorized private inputs, immutable build layout, Apple ARM64 host and the same Verilator toolchain. Set ROOT to the shared repository, FROZEN_VECTOR to the committed candidate source and OUTPUT to a fresh absolute build directory. Run the following in sequence from this experiment's directory.

```sh
python3 -B replay.py baseline "$ROOT" "$OUTPUT"
python3 -B replay.py build "$ROOT" "$OUTPUT" "$FROZEN_VECTOR"
python3 -B replay.py run "$ROOT" "$OUTPUT"
python3 -B replay.py score "$ROOT" "$OUTPUT"
```

The candidate simulates at most 400,000 system clocks and the launcher terminates the bounded process group after 32 wall seconds. A generous wall limit protects the host slot during contention. The single simulation ends before PC33. Application token generation, later positions and post-route timing require their own evidence.

## Live reservation

The controller in `boundary.py` reserves the host immediately after the mandatory heldout run. It leaves the active heldout untouched and suspends its owner's idle run03 successor at the initial wait. The original predecessor check requires 34 positions, 16 matching outputs, 18,477 retirements, the heldout result hash and predecessor process exit. One bounded compilation and candidate execution can then proceed. The controller permits at most 120 wall seconds for the single-worker compile, and releases the original waiting PID after success or failure. An independent liveness guard resumes the same original queue if the boundary owner disappears. The earlier `queue.py` pressure watcher retired before compiling. The public reservation records the live identities and prelaunch evidence. See [reservation.json](reservation.json).
