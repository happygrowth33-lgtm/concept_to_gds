import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import meter


class MeterTests(unittest.TestCase):
    def test_claude_reads_final_totals_without_counting_iterations_twice(self):
        reply = {"total_cost_usd": .017, "modelUsage": {"fixture-model": {}},
                 "usage": {"input_tokens": 7, "cache_read_input_tokens": 5,
                           "cache_creation_input_tokens": 2, "output_tokens": 9,
                           "output_tokens_details": {"thinking_tokens": 3},
                           "iterations": [{"output_tokens": 9}]}}
        r = meter.parse_output("claude", json.dumps(reply))
        self.assertEqual(r["model"], "fixture-model")
        self.assertEqual(list(r["usage"].values()), [14, 5, 2, 9, 3, 23])
        self.assertEqual(r["cost"]["provider_reported_usd"], .017)
        self.assertIsNone(r["cost"]["billed_usd"])

    def test_codex_ndjson_and_agy_json(self):
        event = {"type": "turn.completed", "usage": {"input_tokens": 21,
                 "cached_input_tokens": 3, "output_tokens": 9, "reasoning_output_tokens": 4}}
        raw = json.dumps({"type": "turn.started"}) + "\n" + json.dumps(event)
        r = meter.parse_output("codex", raw, "requested-model")
        self.assertEqual(r["model_source"], "requested")
        self.assertEqual(list(r["usage"].values()), [21, 3, None, 9, 4, 30])
        agy = {"status": "SUCCESS", "usage": {"input_tokens": 7, "cache_read_tokens": 2,
                                               "output_tokens": 9, "thinking_tokens": 4, "total_tokens": 16}}
        r = meter.parse_output("agy", json.dumps(agy))
        self.assertEqual(list(r["usage"].values()), [7, 2, None, 9, 4, 16])

    def test_missing_counts_and_timeout_remain_unknown(self):
        for p, raw in (("codex", "invalid"), ("codex", '{"type":"turn.failed"}'),
                       ("agy", '{"status":"ERROR","usage":{"input_tokens":0,"total_tokens":0}}')):
            r = meter.parse_output(p, raw)
            self.assertTrue(all(value is None for value in r["usage"].values()))
            self.assertIsNone(r["usage_source"])

    def test_model_specific_rates_and_independent_allocation(self):
        record = meter.new_record("id", "instrumentation", "claude", "fixture")
        record["usage"].update(input_tokens=14, cached_input_tokens=5, cache_write_input_tokens=2,
                               output_tokens=9, total_tokens=23)
        card = {"id": "test", "provider": "claude", "model": "fixture",
                "usd_per_million": {"input": 3, "cached_input": 1, "cache_write": 4, "output": 10}}
        meter.apply_cost(record, card, .05)
        self.assertAlmostEqual(record["cost"]["rate_estimate_usd"], 124 / 1_000_000)
        self.assertEqual(record["cost"]["subscription_allocation_usd"], .05)
        self.assertIsNone(record["cost"]["billed_usd"])
        with self.assertRaises(ValueError):
            meter.apply_cost(record, {**card, "model": "other"})
        record = meter.new_record("id", "instrumentation", "claude", "fixture")
        record["usage"].update(input_tokens=14, output_tokens=9, total_tokens=23)
        meter.apply_cost(record, card)
        self.assertIsNone(record["cost"]["rate_estimate_usd"])

    def test_cli_launch_failure_publishes_final_without_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(meter.__file__).resolve()
            run = subprocess.run([sys.executable, str(script), "--root", tmp, "--provider", "claude",
                                 "--purpose", "instrumentation"], input="private fixture prompt", text=True,
                                 env={"PATH": tmp}, capture_output=True)
            self.assertNotEqual(run.returncode, 0)
            payload = Path(run.stdout.strip()).read_text()
            self.assertNotIn("private fixture prompt", payload)
            self.assertEqual(json.loads(payload)["status"], "failed")

    def test_external_import_idempotency_provenance_and_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "external.json"
            data = {"schema": "kv-meter-external/v1", "source": "local-runtime", "source_run_id": "turn-3",
                    "purpose": "experiment", "provider": "new-provider", "model": "small-model",
                    "started_at": "2026-12-06T01:00:00Z", "finished_at": "2026-12-06T01:00:01Z",
                    "elapsed_s": 1, "status": "completed", "round_id": "r2", "cohort": "single",
                    "role": "author", "candidate": "candidate-a", "contract": "contract-1",
                    "usage": {"input_tokens": 8, "output_tokens": 5},
                    "cost": {"billed_usd": {"currency": "USD", "amount": 0, "evidence": "receipt-9"}},
                    "prompt": "private", "response": "private"}
            source.write_text(json.dumps(data))
            record_path = meter.import_run(root, source)
            self.assertEqual(meter.import_run(root, source), record_path)
            record = json.loads(record_path.read_text())
            self.assertEqual(record["origin"], "external_import")
            self.assertEqual(record["usage"]["total_tokens"], 13)
            self.assertIsNone(record["usage"]["cached_input_tokens"])
            self.assertIsNone(record["cost"]["rate_estimate_usd"])
            self.assertEqual(record["cost"]["billed_usd"], 0)
            self.assertEqual(record["cost_evidence"]["billed_usd"], "receipt-9")
            self.assertNotIn("private", record_path.read_text())
            self.assertEqual(meter.dimensions(record), meter.dimensions(data))
            source.write_text(json.dumps({**data, "elapsed_s": 2}))
            with self.assertRaisesRegex(ValueError, "conflicting"):
                meter.import_run(root, source)
            for changes in ({"cost": {"billed_usd": {"currency": "EUR", "amount": 0, "evidence": "receipt"}}},
                            {"usage": {"input_tokens": 2, "cached_input_tokens": 3}},
                            {"started_at": "2026-12-06T01:00:00"},
                            {"elapsed_s": float("nan")}):
                with self.subTest(changes=changes):
                    source.write_text(json.dumps({**data, **changes}))
                    with self.assertRaises(ValueError):
                        meter.import_run(root, source)

    def test_atomic_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "meter/test/metrics.json"
            meter.atomic_write(path, {"status": "running"})
            meter.atomic_write(path, {"status": "completed"})
            self.assertEqual(json.loads(path.read_text())["status"], "completed")
            self.assertEqual(list(path.parent.iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
