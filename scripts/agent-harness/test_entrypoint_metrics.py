"""Exercise telemetry through the public runner and qualifier commands."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


class EntrypointMetricsTests(unittest.TestCase):
    def test_provider_native_estimate_and_missing_bill(self):
        (ROOT / "build").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
            run = Path(tmp)
            role = "system-architect"
            home = run / "homes/design" / role
            skills = home / "skills/hardware-evidence"
            skills.mkdir(parents=True)
            for text in [home / "AGENTS.md", home / "mission.md", skills / "SKILL.md"]:
                text.write_text("fixture")
            (run / "freeze.json").write_text(json.dumps({
                "parent": "ab" * 20, "candidates": {"design": "test"},
                "roles": {role: {"mode": "review", "provider": "claude"}}
            }))
            (run / "bin").mkdir()
            executable = run / "bin/claude"
            payload = json.dumps({"model": "fixture", "usage": {"input_tokens": 12,
                "cache_creation_input_tokens": 4, "cache_read_input_tokens": 1,
                "output_tokens": 3}, "total_cost_usd": 0.00012})
            executable.write_text("#!/bin/sh\ncat >/dev/null\n" + f"echo '{payload}'\n")
            executable.chmod(0o700)
            env = dict(os.environ, PATH=str(run / "bin") + os.pathsep + os.environ["PATH"])
            subprocess.run([sys.executable, HERE / "swarm.py", "review", run, "design",
                            "--role", role, "--allocation-usd", "0.03"], env=env, check=True)
            record = json.loads((run / "meter/design--system-architect/metrics.json").read_text())
            self.assertEqual(record["status"], "completed")
            self.assertEqual(record["usage"]["total_tokens"], 20)
            self.assertEqual(record["cost"]["provider_reported_usd"], 0.00012)
            self.assertEqual(record["cost"]["subscription_allocation_usd"], 0.03)
            self.assertIsNone(record["cost"]["billed_usd"])
            self.assertGreater(record["elapsed_s"], 0)
            self.assertEqual(json.loads((home / "transcript.metrics.json").read_text())["exit_code"], 0)

    def test_missing_compiler_records_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Only Git is available to the runner; executable lookup for Icarus fails.
            (root / "git").symlink_to(shutil.which("git"))
            revision = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
            result = subprocess.run([sys.executable, HERE / "qualify.py", "--parent", revision,
                                     "--candidate", revision, "--out", root / "run"],
                                    env=dict(os.environ, PATH=str(root)), capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            record = json.loads((root / "run/progress.json").read_text())
            self.assertEqual(record["status"], "failed")
            failed = record["stages"][-1]
            self.assertEqual((failed["name"], failed["tool"], failed["status"]), ("compile", "iverilog", "failed"))
            self.assertIsNone(failed["exit_code"])
            self.assertTrue(record["finished_at"])
            self.assertFalse((root / "run/verified.json").exists())


if __name__ == "__main__":
    unittest.main()
