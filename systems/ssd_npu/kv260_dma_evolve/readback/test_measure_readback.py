#!/usr/bin/env python3
"""Deterministic unit and tamper tests for measure_readback.py (Gen1, Gen2, Gen3)."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import measure_readback as mr


HERE = Path(__file__).resolve().parent
GEN1_RUNS = HERE.parent / "gen1" / "model" / "runs.jsonl"


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def make_ffn_stderr_and_arrays(prompt, layers):
    n = mr.PROMPTS[prompt]
    launches = []
    returns = []
    lines = []
    for layer in range(layers):
        for first in range(0, n, 8):
            b = min(8, n - first)
            payload = 4096 * b * 8
            out_copy = (250_000 if (layer == 0 and first == 0) else 0) + (b * 230_000)
            device = 220_000 * 8
            ret_ns = 2600
            kernel = device + ret_ns + out_copy + 3500
            ioctl = kernel + 8000
            submit = ioctl + 12000
            stage = 2_400_000 if first == 0 else 0
            ret_obj = {
                "layer": layer, "transport": "dma", "first": first, "batch": b,
                "write_bytes": payload, "b_responses": payload // 256, "write_fault": 0,
                "pio_words": 0, "out_copy_ns": out_copy, "init_ns": 100,
                "input_prep_ns": stage + 5000, "input_cpu_ns": stage + 4500,
            }
            launch_obj = {
                "layer": layer, "backend": "physical", "first": first, "batch": b,
                "rows": 4096, "outputs": 4096 * b, "cycles": 220_000,
                "bytes": 2_785_280 + 688 * b, "act_beats": 43 * b, "weight_beats": 174_080,
                "result_bytes": payload, "result_words": 0, "flags": 0, "checked": 0,
                "stage_ns": stage, "pack_ns": 3000, "device_ns": device, "return_ns": ret_ns,
                "kernel_ns": kernel, "ioctl_ns": ioctl, "submit_ns": submit + stage,
                "quant_ns": 40_000 if first == 0 else 0, "audit_ns": 0, "convert_ns": 180_000 * b,
            }
            returns.append(ret_obj)
            launches.append(launch_obj)
            lines.append("PFL_RETURN " + " ".join(f"{k}={v}" for k, v in ret_obj.items()))
            lines.append("PFL_LAUNCH " + " ".join(f"{k}={v}" for k, v in launch_obj.items()))
    return "\n".join(lines) + ("\n" if lines else ""), launches, returns


def make_qkv_stderr_and_summary(prompt, qkv_layers, converter):
    n = mr.PROMPTS[prompt]
    lines = []
    cycles_sum = 0
    ioctl_sum = 0
    convert_sum = 0
    tiles = 0
    for layer in range(qkv_layers):
        for first in range(0, n, 8):
            b = min(8, n - first)
            payload = 1536 * b * 8
            cyc = 82_000
            out_copy_equiv = b * 88_000
            ioctl = cyc * 8 + out_copy_equiv + 18_000
            conv = (40_000 if converter == "neon" else 90_000) * b
            row = {
                "layer": layer, "backend": "physical", "first": first, "batch": b,
                "rows": 1536, "bytes": 1_044_480 + 688 * b, "cycles": cyc, "flags": 0,
                "write_bytes": payload, "b_responses": (payload + 255) // 256,
                "stage_ns": 900_000 if first == 0 else 0, "ioctl_ns": ioctl,
                "quant_ns": 35_000 if first == 0 else 0, "convert_ns": conv,
                "converter": converter,
            }
            lines.append("QKV_LAUNCH " + " ".join(f"{k}={v}" for k, v in row.items()))
            cycles_sum += cyc
            ioctl_sum += ioctl
            convert_sum += conv
            tiles += 1
    return "\n".join(lines) + ("\n" if lines else ""), {
        "tiles": tiles,
        "signed_outputs": qkv_layers * n * 1536,
        "cycles": cycles_sum,
        "ioctl_ns": ioctl_sum,
        "convert_ns": convert_sum,
    }


class TestMeasureReadback(unittest.TestCase):
    def test_gen1_determinism_and_invariants(self):
        r1 = mr.run_analysis(GEN1_RUNS)
        r2 = mr.run_analysis(GEN1_RUNS)
        j1 = json.dumps(r1, indent=2, allow_nan=False)
        j2 = json.dumps(r2, indent=2, allow_nan=False)
        self.assertEqual(j1, j2)
        self.assertTrue(r1["cohorts"]["gen1"]["matches_canonical_gen1_sha256"])
        self.assertEqual(r1["cohorts"]["gen1"]["request_count"], 42)
        storage_dma = r1["cohorts"]["gen1"]["timed_medians_by_prompt_and_arm"]["storage"]["dma"]
        self.assertEqual(storage_dma["ffn_dma_write_bytes"], 917_504)
        self.assertAlmostEqual(storage_dma["median_ffn_out_copy_ms"], 7.1465905, places=6)
        self.assertEqual(r1["production_reservations"]["op6_legacy_linear"]["opcode"], 6)
        self.assertEqual(r1["production_reservations"]["op6_legacy_linear"]["production_files_modified"], [])

    def test_gen2_and_gen3_raw_group_ingestion_and_tamper_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            g2 = root / "gen2" / "model"
            g3 = root / "gen3" / "model"
            g2.mkdir(parents=True)
            g3.mkdir(parents=True)

            # Incomplete manifest check
            (g2 / "manifest.json").write_text(json.dumps({"begin": "t0"}))
            (g2 / "runs.jsonl").write_text("")
            incomplete = mr.run_analysis(GEN1_RUNS, gen2_path=g2.parent)
            self.assertFalse(incomplete["cohorts"]["gen2"]["available"])

            # Populate complete 32-request Gen2 schedule
            g2_schedule = [("short", 4, 0, True)]
            for name in ("short", "storage", "holdout"):
                g2_schedule.append((name, 18, 0, True))
            orders = [(0, 1, 18, 4), (4, 18, 1, 0), (1, 4, 0, 18),
                      (18, 0, 4, 1), (4, 18, 1, 0), (0, 1, 18, 4)]
            for k, order in enumerate(orders):
                for arm in order:
                    g2_schedule.append((("short", "storage")[k % 2], arm, 1 + k // 2, False))
            for arm in (0, 4, 18, 1):
                g2_schedule.append(("holdout", arm, 0, False))

            g2_lines = []
            for prompt, depth, rnd, audit in g2_schedule:
                active = min(depth, 17)
                err_txt, launches, returns = make_ffn_stderr_and_arrays(prompt, active)
                label = f"{rnd}-{prompt}-L{depth}" + ("-qualify" if audit else "")
                (g2 / f"{label}.stderr").write_text(err_txt)
                out_obj = {"prefill_s": 0.30, "ttft_s": 0.31, "elapsed_s": 1.45 if prompt == "short" else 2.25}
                (g2 / f"{label}.json").write_text(json.dumps(out_obj))
                g2_lines.append(json.dumps({
                    **out_obj, "arm": f"L{depth}", "requested_layers": depth,
                    "actual_layers": list(range(active)), "prompt": prompt, "round": rnd,
                    "verified": audit, "host_before": {"quiet": True},
                    "pfl_launch": launches, "pfl_return": returns,
                }))
            (g2 / "runs.jsonl").write_text("\n".join(g2_lines) + "\n")
            (g2 / "manifest.json").write_text(json.dumps({"begin": "t0", "end": "t1"}))

            # Populate complete 42-request Gen3 schedule
            g3_arms = ((0, "scalar"), (18, "scalar"), (0, "neon"), (18, "neon"))
            g3_orders = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))
            g3_schedule = []
            for name in ("short", "storage", "holdout"):
                for conv in ("scalar", "neon"):
                    g3_schedule.append((0, name, 18, conv, True))
            for rnd in range(1, 5):
                for i, name in enumerate(("short", "storage")):
                    for code in g3_orders[(rnd - 1 + 2 * i) % 4]:
                        g3_schedule.append((rnd, name, *g3_arms[code], False))
            for qkv, conv in g3_arms:
                g3_schedule.append((0, "holdout", qkv, conv, False))

            g3_lines = []
            first_g3_stderr = None
            for rnd, prompt, qkv, conv, qualify in g3_schedule:
                ffn_txt, launches, _ = make_ffn_stderr_and_arrays(prompt, 17)
                # Gen3 PFL_LAUNCH includes converter field
                ffn_lines = []
                for line in ffn_txt.splitlines():
                    if line.startswith("PFL_LAUNCH "):
                        line = line + f" converter={conv}"
                    ffn_lines.append(line)
                qkv_txt, qkv_sum = make_qkv_stderr_and_summary(prompt, qkv, conv)
                full_err = ("\n".join(ffn_lines) + "\n" + qkv_txt).encode("utf-8")
                label = f"{rnd}-{prompt}-q{qkv}-{conv}" + ("-qualify" if qualify else "")
                err_p = g3 / f"{label}.stderr"
                out_p = g3 / f"{label}.json"
                if first_g3_stderr is None:
                    first_g3_stderr = err_p
                err_p.write_bytes(full_err)
                out_obj = {"prefill_s": 0.35, "ttft_s": 0.36, "elapsed_s": 1.50 if prompt == "short" else 2.35}
                out_bytes = json.dumps(out_obj).encode("utf-8")
                out_p.write_bytes(out_bytes)
                g3_lines.append(json.dumps({
                    **out_obj, "arm": f"q{qkv}-{conv}", "round": rnd, "prompt": prompt,
                    "qkv_layers": qkv, "converter": conv, "qualify": qualify,
                    "host_before": {"busy_cores_0_2": 0.02,
                                    "busy_fraction": {"cpu0": 0.01, "cpu1": 0.01, "cpu2": 0.0}},
                    "stderr_sha256": sha_bytes(full_err),
                    "stdout_sha256": sha_bytes(out_bytes),
                    "counts": {
                        "PFL": {
                            "tiles": len(launches),
                            "signed_outputs": 17 * mr.PROMPTS[prompt] * 4096,
                            "cycles": sum(x["cycles"] for x in launches),
                            "ioctl_ns": sum(x["ioctl_ns"] for x in launches),
                            "convert_ns": sum(x["convert_ns"] for x in launches),
                        },
                        "QKV": qkv_sum,
                    },
                }))
            (g3 / "runs.jsonl").write_text("\n".join(g3_lines) + "\n")
            (g3 / "manifest.json").write_text(json.dumps({"begin": "t0", "end": "t1"}))

            full = mr.run_analysis(GEN1_RUNS, gen2_path=g2.parent, gen3_path=g3.parent)
            self.assertTrue(full["cohorts"]["gen2"]["available"])
            self.assertTrue(full["cohorts"]["gen3"]["available"])
            self.assertEqual(
                full["cohorts"]["gen2"]["timed_medians_by_prompt_and_layers"]["storage"]["L18"]["ffn_dma_write_bytes"],
                17 * 917_504,
            )
            self.assertEqual(
                full["cohorts"]["gen3"]["timed_medians_by_prompt_and_arm"]["storage"]["q18-neon"]["total_dma_write_bytes"],
                17 * 917_504 + 18 * 344_064,
            )

            # Tamper with a Gen3 raw stderr file -> must fail closed on SHA-256 verification
            first_g3_stderr.write_bytes(first_g3_stderr.read_bytes() + b"\n")
            with self.assertRaises(ValueError):
                mr.run_analysis(GEN1_RUNS, gen2_path=g2.parent, gen3_path=g3.parent)

    def test_qualification_rejected_gen3_raw_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            g3_root = Path(tmp) / "gen3-rejected"
            g3 = g3_root / "model"
            g3.mkdir(parents=True)
            (g3 / "manifest.json").write_text(json.dumps({"begin": "t0"}))

            ffn_txt, launches, _ = make_ffn_stderr_and_arrays("storage", 17)
            ffn_lines = [
                (line + " converter=neon" if line.startswith("PFL_LAUNCH ") else line)
                for line in ffn_txt.splitlines()
            ]
            qkv_txt, _ = make_qkv_stderr_and_summary("storage", 18, "neon")
            raw_err = ("\n".join(ffn_lines) + "\n" + qkv_txt).encode("utf-8")
            label = "0-storage-q18-neon-qualify"
            (g3 / f"{label}.stderr").write_bytes(raw_err)
            (g3 / f"{label}.json").write_text(json.dumps({
                "prefill_s": 4.2, "ttft_s": 4.25, "elapsed_s": 5.4,
            }))
            (g3 / "runs.jsonl").write_text("")
            (g3_root / "rejection.json").write_text(json.dumps({
                "disposition": "rejected in qualification",
                "trial": label,
                "stderr_sha256": sha_bytes(raw_err),
                "timed_rounds": 0,
            }))

            res = mr.run_analysis(GEN1_RUNS, gen3_path=g3_root)
            g3_rep = res["cohorts"]["gen3"]
            self.assertTrue(g3_rep["available"])
            self.assertEqual(g3_rep["status"], "qualification_rejected_raw_groups")
            self.assertEqual(g3_rep["timed_rounds"], 0)
            self.assertEqual(len(g3_rep["per_request"]), 1)
            self.assertEqual(g3_rep["per_request"][0]["total_dma_write_bytes"], 17 * 917_504 + 18 * 344_064)
            self.assertEqual(len(launches), 68)


if __name__ == "__main__":
    unittest.main()
