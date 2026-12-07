# Independent Gemma prefill review

The combined KV260 image keeps the two-port KHH1 output head active in both
arms. The PFL1 arm replaces the two layer-zero gate and up matmuls in Gemma
3 270M Q8_0 prefill. The original matrix output tensors feed the existing
GEGLU and down projection. The frozen head and original FFN remain in
decode. The A/B uses the identical bitstream, driver, client and libraries
with the PFL switch changed between trials.

The output numerical contract is exact signed Q40 for every device value.
The runtime casts directly to binary32 before scaling by 2⁻⁴⁰, so it rounds
once. In the two archived native ARM captures, 139,264 output values pass
the projection tolerance `abs(error) <= 1e-5 + 1e-5*abs(native)`. Of these,
39,293 have identical binary32 bits. The largest errors are 9.537e-7 for gate
and 1.907e-6 for up. This replay measures numerical agreement on prior
CPU captures. The live qualification separately checks FP32 model outputs
through the token oracle and raw Q40 words through the independent integer
oracle.

The Apple ARM run used the full Gemma graph with a software transport.
Independent raw checks recomputed 24,576 short and 114,688 storage values
against the pinned model and verified both packed activation digests.
Both mocked and native dispatch matched all 16 reference IDs and delivery
bytes per prompt. Separate intentional transport and data errors aborted
before either original projection consumed a result. See
`short-mock-trace.json`, `storage-mock-trace.json` and `mock-app.json`.
These are software integration checks.

| Frozen prompt | Positions per command | Total AXI input | Total result PIO bytes | Total 32-bit PIO reads |
| --- | --- | ---: | ---: | ---: |
| Short | 6 | 2,789,408 | 196,608 | 49,152 |
| Storage | 8, 8, 8, 4 | 11,160,384 | 917,504 | 229,376 |

The input allocation transfers gate rows followed by up rows and includes
688 bytes of padded activation data per token. The driver reads results
in row-then-token order, low 32 bits before high, from the register
aperture. Counts are checked against returned PIO bytes separately from
the DMA input. Source inspection found and reported a timeout ownership
edge. The revised driver rejects new writable sessions or mappings while
the prior DMA request remains in flight. The deployment wrapper stops on
any application failure and requires both engines to be idle before
restoring the starter image.

The RTL transport bench, recompiled from combined image source commit
`a632f563eab7eb8354356b6aa737f9a61034331e`, observed 116 AR stalls and
363 R idle cycles
across the directed test, plus malformed bounds, split and stalled AXI-Lite
access, a read fault with four outstanding bursts, drain and restart. The
24 scored values on each valid B8/R3 transaction matched. The physical
client fixture independently covers four commands, 61 checked values
and five malformed descriptors. The archived fixture result in this
directory came from its ARM userspace double.

## Replay

Run from the main checkout with Python 3.11 or later.

```sh
root=build/kv260-gemma-live-ffn
review=$root/review
orch=build/kv260-gemma-evolution/systems/ssd_npu
oracle=$orch/gemma_board/evidence/ollama.json
holdout=$orch/gemma_evolution/holdout.json
model=build/kv260-gemma-board/build/local/model.gguf

python3 "$review/numeric.py" "$model" build/claude-kv260-compute/capture-data
python3 "$review/self_test.py" build/kv260-max-campaign/khh1-img-02-213m/physical/model "$oracle" "$holdout"
python3 "$review/check_fixture.py" "$root/board/pfl1_fixtures/vectors" \
  --raw "$review/fixture-offline-raw.jsonl" --offline-double

bench=$root/tb-check/designs/kv260_live_prefill/tb/kv260_live_prefill_tb.sv
data=$root/tb-check/build/board-replay
candidate=$root/pfl1-combined-img02/source
iverilog -g2012 -s kv260_live_prefill_tb -o /tmp/nexus-pfl-rtl.vvp "$bench" "$candidate"/rtl/*.v
vvp /tmp/nexus-pfl-rtl.vvp "+ddr=$data/ddr.hex" "+q40=$data/q40.hex"
```

Use `check_fixture.py VECTORS --raw PREFILL_FIXTURES_JSONL` on a board
capture. The default requires the actual device-ioctl marker.
`check_run.py MODEL_EVIDENCE OLLAMA HOLDOUT --firmware-sha SHA
--pfl-reference-hz HZ` reads the raw model stderr, run manifest and all 17
trials. Supply the independently attested bitstream SHA and live PL0
reference from the deployment evidence. The checker tests exact Ollama
IDs and delivered bytes, native path use, combined result reuse, Q40
counts, data boundaries, KHH1 certificates plus fallback parity, and
paired application, prefill and after-first-token timing. Firmware route,
physical fixture identity, clock readback, and board restoration remain
separately traceable in the deployment records.

With a locally captured `PFL_TRACE` from an untimed qualification,
`check_trace.py MODEL TRACE POSITIONS` reads packed activation bytes
and every signed Q40 output. It recomputes the full matrix from the pinned
model and rejects a wrong output, a swapped row/token, a short final tile
or trailing data. Where archived input is applicable, use the corresponding
`--expected-activation-sha` from `numeric.json`. The real packed input
and result dumps stay local. They are unnecessary for publishing the
verifier and report.

`self-test.json` records synthetic PFL telemetry over archived authentic
KHH1 logs. This tests the evaluator and cannot establish PFL board
performance. The external Claude review independently challenged the
arithmetic, CPU bypass and matched-image experiment. Its suggestions
about separate projection launches were specific to its assumed design.
This design uses one combined gate/up result per tile.

## Physical acceptance

The source manifest binds the acquisition runner to SHA256
`43d497de96897eb1d6f00c08bb5a6c69b2aa215c30063713dfb59475d945739b`.
The revised acquisition interleaves short qualification before search,
then storage and holdout qualification before the held-out pair. The 12
search trial positions and 2 held-out trial positions relative to their
own partners are unchanged. The independent replay recognizes this order
only for that exact runner digest.

The physical replay checked 17 application outputs and 289 KHH1 head
decisions, with zero fallback. Independent arithmetic matched all
217,088 Q40 values from the three raw physical qualification captures.
The held-out prompt has 19 positions, in 8, 8, and 3 position tiles.
Four device-ioctl fixture commands also returned 61 exact Q40 values.
Linux rejected all five invalid fixture descriptors.

The search paired median change in end-to-end rate was **−0.13%**,
with effects from −0.14% to +0.19% across its three rounds. The
individual-arm medians were 3.4248 and 3.4314 tokens/s. The median
paired prefill time increased by 3.33%. The held-out rate changed
from 3.2007 to 3.0587 tokens/s, a 4.43% regression. The candidate
does not meet the historical all-pairs-positive and +3% paired
median performance criterion.

The deterministic result JSONs report full board performance,
validation and qualified trace counts separately. Keep raw byte
dumps in the local evidence archive. The release manifest includes
their independent digest-based results.
