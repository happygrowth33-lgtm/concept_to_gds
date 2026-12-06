# Live experiment monitor

Run with Python 3.11+ on the computer containing the experiment evidence. Pass
the pilot directory on disk or a new campaign's evidence directory.

```sh
python3 scripts/agent-harness/monitor.py /absolute/path/to/build/kv-design-review.ZyMNg3QN --port 8765
```

Open the printed loopback URL. The page polls every three seconds. The local
server exposes a page and an aggregate JSON snapshot. Candidate inputs, prompts
and transcripts stay on disk. Timestamps on file-backed events are write times.
The stage and meter tables show the latest reported state. An interrupted
process can leave its last state on disk. Browser connection status reports
successful polling.

| Relative path inside selected directory | Dashboard measurement |
| --- | --- |
| `publish/build/baseline-score/verified.json` | Qualifier's baseline with 36 per-query cycle counts |
| `role-*/result.json` plus `role-*/qualification/verified.json` | Trial wall time and outcome; qualified cycles and reduction for matching parent, fixture and case IDs |
| `publish/build/experiment-gds/verified.json` | Routed timing, area, estimated power and routing violations |
| `publish/build/experiment-gds/campaign/closure/design/check.metrics.json` | GDS qualification wall time |
| `meter/*/metrics.json` or `telemetry/*/metrics.json` | Provider usage, purpose, elapsed time and four distinct cost sources |
| `qualifications/*/progress.json` or `progress.json` | Tool stages, duration and most recently reported status |
| `board-runs/*.json` and matching `.log` | Chronological full-model throughput, calculated from delivered output tokens and wall seconds |

A dash denotes an unavailable measurement. A successful trial requires a
matching qualifier manifest. One pilot's pass count or cycle reduction is
descriptive. Policy improvement needs a matched-budget, independently scored
comparison on held-out workloads.

## Record a physical board run

Have the trusted board evaluator write `board-runs/<run-id>.log`, containing
the actual board output, token comparison and timing evidence. It then writes
a JSON summary with the same basename via temporary file and atomic rename.
The monitor checks the designated log's byte digest and the evaluator's
exact-token verdict. The evaluator owns physical attestation, workload timing
and output correctness. For a comparable time series, bind the model and
tokenizer hashes, quantization, prompt mix, output caps, clock configuration
and timer definition into one frozen contract and hash that file.

| JSON field | Required value |
| --- | --- |
| `board`, `model`, `execution` | `KV260`, `Gemma 3 270M`, and `cpu` or `cpu+pl` |
| `candidate` | Full 40-character lowercase Git commit |
| `bitstream_sha256` | 64 lowercase hex characters when execution uses PL |
| `contract_sha256`, `evidence_sha256` | 64 lowercase hex characters for frozen workload contract and paired .log |
| `measured_at` | ISO 8601 timestamp with UTC offset |
| `exact_tokens_pass` | Boolean true from evaluator |
| `boundary` | `prompt_to_final_delivery` |
| `output_tokens`, `elapsed_s` | Positive delivered token count and positive wall seconds spanning submission through final delivery, including prefill and transfers |

Run `python3 scripts/agent-harness/test_monitor.py` to exercise live reads,
digest failures, missing metrics and qualification consistency.

## Model × round matrix

The first table pivots observed provider/model/purpose rows against round IDs.
Select one cohort. Model names and rounds come from the records, so adding a
new provider requires no dashboard configuration. Set `cohort` (a frozen
comparison protocol ID), `round_id` (string or integer) and a deterministic
`validator.passed` boolean in each run's meter metrics. Each cell gives the
observed verdict, provider tokens, wall time and provider-reported cost. A
missing measurement appears as a dash. Repeats occupy separate lines. The
details show aggregate totals with numerator/denominator coverage and all four
cost sources. Chronological records show changes against the preceding
validated observation for the same purpose/model/cohort in a different round.
Use distinct cohorts when budgets, workloads or acceptance inputs change.
This is descriptive telemetry; policy promotion requires independent repeats.

To attribute physical or RTL performance to a particular agent invocation, the
owner can write `meter/<run-id>/attribution.json` beside its metrics. Set
`run_id`, `round` (string), `harness` and `candidate` (full Git commits).
Set `qualifier_parent` to the exact frozen parent in a matching candidate's
`qualifications/<name>/verified.json` or pilot role qualification file. For
board throughput, set `board_run` to the basename of a verified board run.
If this invocation is the historical `role-<provider>/result.json` trial,
also set `role_result` to its role to prevent double counting. Hardware deltas
compare matching qualifier parent/acceptance/case IDs for RTL, or matching
board workload contract for throughput. Unlinked hardware results stay on
their own evidence rows with the model labeled unknown.
