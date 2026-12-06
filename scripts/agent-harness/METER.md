# Provider usage and cost meter

Run one CLI prompt with a read-only role from an empty working directory. The command
prints the metrics file path. The provider's JSON response is parsed in memory. Metrics
contain model and numeric telemetry. The CLI retains its usual authentication.

```sh
printf 'Reply OK.' | python3 scripts/agent-harness/meter.py \
  --root build/my-campaign --provider claude --purpose instrumentation
```

Use `--provider codex`, `claude` or `agy`. Select a backend with `--model`.
Only `instrumentation` and `experiment` are accepted purpose values. Use
`--timeout SECONDS` to bound each call. Command prompts are supplied on stdin
to the meter. AGY requires its print prompt as a child process argument.

Each call creates `meter/<uuid>/metrics.json` under the experiment root.
The meter writes the initial state and atomically replaces it at completion.
Times use UTC, elapsed time uses the monotonic host clock. Elapsed time covers
CLI startup, provider latency and shutdown. A hard kill of the meter itself can
leave a start record. Raw transcripts and prompts are excluded from this file.

| Measurement | Convention |
| --- | --- |
| Input tokens | Includes cached reads and cache writes. Claude reports separate uncached/read/write counts, which the meter sums once. Codex and AGY supply input counts directly. |
| Output tokens | Provider-reported output count. Any reported reasoning, thinking and cache counts are displayed as breakdowns. |
| Total tokens | Native total where provided, otherwise input plus output when both exist. An AGY timeout envelope with placeholder zero counters yields unknown usage. |
| Model | CLI-reported identifier or list of model names. A user-selected model has provenance `requested` when the CLI omits its effective model. |
| Provider-reported USD | Native `total_cost_usd` on Claude JSON. This can be list-price-equivalent for a subscription. |
| Rate estimate USD | Caller-provided USD per million input, cached read, cache creation and output tokens. Requires a matching provider/model identifier and the needed usage breakdown. |
| Subscription allocation USD | Explicit user allocation for this run. Supply `--allocation-usd AMOUNT` using your accounting policy. |
| Billed USD | Reserved for reconciled billing evidence. The wrapper sets this field to null. |

Missing or ambiguous measurements have JSON null values. A failed CLI can still
report real usage, which is retained. Missing final usage on a timed-out run
leaves its cost unknown. Keep estimates, allocations and eventual invoice
amounts as alternative cost views. Subscription allocation requires an elected
billing period and allocation denominator.

A rate card file passed to `--rates FILE` has the following shape. Replace the
illustrative rates, provider, model and ID with a dated local pricing source.
A model that mixes multiple priced backends requires separate pricing
reconciliation. Use reported provider cost if available.

```json
{
  "id": "example-fixture-only",
  "provider": "claude",
  "model": "fixture-model",
  "usd_per_million": {"input": 3, "cached_input": 1, "cache_write": 4, "output": 10}
}
```

The estimate is `((input - cached - writes) × input_rate + cached × cached_rate
+ writes × write_rate + output × output_rate) / 1,000,000`. A known total,
consistent input components and all consequential counts are required. The
rate card and its identifier are stored with the estimate for auditing.

Codex normalization consumes one `turn.completed` event for a single-call
record. Claude normalization reads its aggregate usage once, excluding the
nested iteration breakdowns. AGY keeps its native total and thinking count.
For authenticated smoke checks, use short prompts and inspect the emitted
record. To exercise the parsers and failure paths offline, run
`python3 scripts/agent-harness/test_meter.py`.

## Other providers and experiment dimensions

Native calls accept `--round-id`, `--cohort`, `--role`, `--candidate` and
`--contract`. Use a full candidate commit SHA and the owner's immutable
contract checksum for attribution to a specific hardware run. The operator
can instead supply descriptive identifiers for exploratory grouping.

A new API or local inference runner can supply a terminal usage record in
the format below. This command performs a local file import. It requires no
API credentials, new provider backend or network service.

```sh
python3 scripts/agent-harness/meter.py import --root build/my-campaign --file external.json
```

Illustrative input for an externally produced **engineering-agent** call:

```json
{
  "schema": "kv-meter-external/v1",
  "source": "my-inference-runtime",
  "source_run_id": "trial-001",
  "provider": "local-runtime",
  "model": "example-model-revision",
  "purpose": "experiment",
  "status": "completed",
  "started_at": "2026-12-06T10:00:00Z",
  "finished_at": "2026-12-06T10:00:04Z",
  "elapsed_s": 4,
  "round_id": "r1",
  "cohort": "single-agent",
  "role": "rtl-author",
  "candidate": "candidate-a",
  "contract": "owner-contract-1",
  "usage": {"input_tokens": 900, "output_tokens": 100},
  "cost": {
    "provider_reported_usd": {"currency": "USD", "amount": 0.003, "evidence": "provider-run-usage/001"}
  }
}
```

Omit unknown metrics or encode individual fields as null. Count input
including cached and written cache tokens, and output including reasoning.
Any known total must agree with these counts. All cost categories accept only
USD amounts with a short provenance identifier. These include
`provider_reported_usd`, `rate_estimate_usd`, `subscription_allocation_usd`
and `billed_usd`. For billed amounts use a reconciled billing record
identifier. The importer validates field shape and requires timezone-aware
timestamps. Store only public identifiers in the optional dimension fields.

The monitor identifies imported records with `origin=external_import`,
`source_run_id` and a SHA-256 digest of the complete input file. An identical
retry is idempotent, including across simultaneous ingesters. Conflicting
payloads for the same source and source run ID fail. The importer copies only
named metadata fields and counters. Imported usage, costs and candidate and
contract labels are statements by the external producer. Engineering
promotion still requires independent qualification of matching Git revisions
and the fixed workload.
