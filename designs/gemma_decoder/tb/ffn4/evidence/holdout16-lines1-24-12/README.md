# Scalar img03 on the frozen heldout prompt

At zero-based output 7, TOKEN position 25 consumed the preceding hardware result 563 and produced **506 in DDR and MMIO**. Position 26 consumed the returned 506. Native A53 and Ollama independently expected 506. The separate hybrid img02 board record produced 496 at that output on the same prompt and preceding seven IDs. These observations distinguish the systems at this input. The hybrid fault mechanism and physical img03 behavior remain unmeasured here. [Eighth-output checkpoint and raw prefix digest](index7.json)

The 19 prompt inputs and 16 response IDs came from the pinned 3-thread native A53 capture and separate heldout Ollama capture. Every returned ID matched both oracles, and the frozen GGUF vocabulary pieces reproduced their 60 response bytes. The RTL ran 34 TOKEN calls, consumed 15 real MMIO returns as decode inputs, and executed 612 striped FFNs with 18,477 total descriptor retirements and 33 watched results. The comparison covers the winning ID at each output. [Exact request and pieces](request.json) · [Outcome, original model and simulator hashes, and measured counters](result.json)

| Modeled MMIO interval | Decoder clocks |
|---|---:|
| Reset through first TOKEN submission | 1,072 |
| First submission through first output | 77,593,646 |
| First output through final output | 108,933,798 |
| First submission through final output | 186,527,444 |
| Reset through final output | 186,528,516 |

The full-top simulator used scalar RTL 692b0fa, M4 attention, READ_LINES=1, and the frozen img03 physical-source archive cb952992. It ran with earliest R/B delays of 24/12 decoder clocks and observed both minima. The same binary, ROM, 78 mapped simulator inputs, 77 unique staged files and read-only arenas had passed short and storage. Each port has an AXI record for each retirement. The separate local address detail covers prompt position 6. No physical wall time or throughput is derived here. [Complete MMIO spans](position-timing.csv) · [Frozen staged-input inventory](../storage16-lines1-24-12/staged-inputs.sha256)

Before the full replay, submitting ID 262144 caused RTL status 38 and exit 2 before any TOKEN descriptor issued. The full-result scorer also rejected an invalid first MMIO ID and a substituted first feedback submission. A separate mutation replacing the observed position-25 DDR result with hybrid ID 496 was rejected at output 7. The offline mutations operate on copies of the positive trace. [Illegal control output](illegal-input.err) · [Checked feedback loop](../../ffn_system.cpp) · [Independent scorer](../../ffn_request_score.py)

The canonical invocation ran once with OS nice +20 from the verified native ROM directory. OUTPUT was a new evidence directory. FIXTURE was produced with the frozen native/Ollama files using ffn_request_fixture.py --prompt holdout. The initial queue attempt stopped before any simulator launch when the joined predecessor reported per-arm observations under host_delivery. The resumed controller independently verified both raw predecessor traces, output bytes, source pins and terminal receipt e75170bce4e00635183f3f1251ef3bb4b82cc7d3e7b3652bf450a237573c087e. The original heldout inputs and simulator stayed frozen throughout.

```sh
(cd "$MODEL_ROM_DIR" && "$SIM" "$FIXTURE" normal 400000000 striped "$OUTPUT" 24 12)
```

The local native A53 record, GGUF, arena files, FFN byte dumps and complete vendor stage archive remain available to the release owner. The public archive retains compressed full, logical, AXI and position-6 traces, plus MMIO spans and the exact source/trace digests. The heldout is separate from the fixed short/storage performance aggregate.
