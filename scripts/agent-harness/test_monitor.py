"""Integration checks for changing local evidence and the board measurement boundary."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

import monitor


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.proc = subprocess.Popen([sys.executable, "-B", monitor.__file__, self.root, "--port", "0"],
                                     stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.shutdown)
        self.url = self.proc.stdout.readline().strip()

    def shutdown(self):
        self.proc.terminate()
        self.proc.wait(timeout=5)
        self.proc.stdout.close()

    def dump(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data))
        temp.replace(path)

    def get(self):
        with urllib.request.urlopen(self.url + "api/snapshot", timeout=3) as response:
            return json.load(response)

    def test_board_arrival_hash_rejection_and_private_files(self):
        self.assertEqual(self.get()["board"], [])
        data = dict(board="KV260", model="Gemma 3 270M", execution="cpu",
                    boundary="prompt_to_final_delivery", measured_at="2026-12-01T12:34:56Z",
                    candidate="a"*40, contract_sha256="b"*64, exact_tokens_pass=True,
                    evidence_sha256=hashlib.sha256(b"board-test").hexdigest(), output_tokens=12,
                    elapsed_s=2.4)
        name = "board-runs/run1.json"
        self.dump(name, data)
        self.assertEqual(self.get()["errors"], [name])
        log = self.root / "board-runs/run1.log"
        log.write_bytes(b"board-test")
        self.assertEqual(self.get()["board"][0]["rate"], 5)
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(self.url + "board-runs/run1.log")
        self.assertEqual(error.exception.code, 404)
        error.exception.close()
        log.write_bytes(b"changed")
        self.assertEqual(self.get()["board"], [])
        self.assertEqual(self.get()["errors"], [name])

    def test_qualifications_meter_and_stage(self):
        parent, candidate = "1"*40, "2"*40
        q = dict(parent=parent, candidate=parent, inputs_sha256={monitor.FIXTURE: "a"*64},
                 gemma_cycles={f"gemma_{i}": 2 for i in range(36)}, total_cycles=72)
        self.dump("publish/build/baseline-score/verified.json", q)
        q.update(candidate=candidate, gemma_cycles={f"gemma_{i}": 1 for i in range(36)}, total_cycles=36)
        self.dump("role-codex/qualification/verified.json", q)
        self.dump("role-codex/result.json", dict(provider="codex", parent=parent, candidate=candidate,
                  status="rtl_pass", elapsed_s=1.5, functional_cases=50, cycles=36))
        self.dump("meter/smoke/metrics.json", dict(schema_version=1, purpose="instrumentation",
                  run_id="smoke", provider="claude", status="completed", elapsed_s=1.0,
                  usage={"output_tokens": 4}, cost={"provider_reported_usd": 0}))
        self.dump("qualifications/live/progress.json", dict(schema="qualification.v1",
                  candidate=candidate, target="rtl", status="passed",
                  stages=[{"name":"replay","status":"passed","tool":"vvp","elapsed_seconds": 0.1}]))
        data = self.get()
        self.assertEqual(data["roles"][0]["delta"], 50)
        self.assertEqual(data["meter"][0]["provider_reported_usd"], 0)
        self.assertIsNone(data["meter"][0]["billed_usd"])
        self.assertEqual(data["stages"][0]["tool"], "vvp")
        q["total_cycles"] = 39
        self.dump("role-codex/qualification/verified.json", q)
        self.assertIsNone(self.get()["roles"][0]["cycles"])
        self.assertEqual(self.get()["roles"][0]["status"], "Evidence pending")

    def test_two_models_two_rounds_distinct_cost_sources_and_model_changes(self):
        for model in ("one", "two"):
            for round_id in (1, 2):
                run_id = f"{model}-{round_id}"
                self.dump(f"meter/{run_id}/metrics.json", dict(
                    schema_version=1, run_id=run_id, provider="custom", model=model,
                    purpose="instrumentation", status="completed", cohort="dot-v1", round_id=round_id,
                    validator={"passed": model == "one"}, elapsed_s=10/round_id,
                    started_at=f"2026-12-0{round_id}T10:00:00Z",
                    finished_at=f"2026-12-0{round_id}T10:01:00Z",
                    usage={"total_tokens": 300-100*round_id},
                    cost={"rate_estimate_usd": None if round_id == 1 else 0.05}))
        snap = self.get()
        self.assertEqual(len(snap["matrix"]), 2)
        for group in snap["matrix"]:
            self.assertEqual(group["runs"], 2)
            self.assertEqual(group["totals"]["total_tokens"], [300, 2])
            self.assertEqual(group["totals"]["rate_estimate_usd"], [0.05, 1])
            self.assertEqual(group["totals"]["billed_usd"], [0, 0])
        by_id = {row["run_id"]: row for row in snap["history"]}
        self.assertEqual(by_id["one-2"]["total_tokens_change"], -100)
        self.assertEqual(by_id["one-2"]["elapsed_s_change"], -5)
        self.assertIsNone(by_id["two-2"]["total_tokens_change"])
        self.assertFalse(by_id["two-2"]["check"])
        self.assertEqual({(r["model"], r["round"]) for r in snap["history"]},
                         {(m, str(i)) for m in ("one", "two") for i in (1, 2)})


if __name__ == "__main__":
    unittest.main()
