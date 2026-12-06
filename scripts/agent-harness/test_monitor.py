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


if __name__ == "__main__":
    unittest.main()
