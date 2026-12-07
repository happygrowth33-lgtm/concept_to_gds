#!/usr/bin/env python3
"""Exercise the offline evaluator, using historical head logs and synthetic FFN telemetry."""

import argparse
import datetime as dt
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import check_run as judge
import check_trace
import numeric


def render(mark, fields):
    return mark + " " + " ".join(f"{key}={value}" for key, value in fields.items())


def iso(tick):
    return (dt.datetime(2026, 12, 8, tzinfo=dt.timezone.utc) +
            dt.timedelta(seconds=tick)).isoformat()


def shadow(historical, oracle, holdout, out):
    old_rows = judge.json_lines(historical / "runs.jsonl")
    existing = {(x["round"], x["prompt"]): x for x in old_rows
                if x["arm"] == "pl" and not x["verified_native"]}
    records = []
    for i, (rnd, prompt, arm, verify) in enumerate(judge.benchmark_plan()):
        parent_r = 0 if prompt == "holdout" else (rnd or 1)
        parent_run = existing[(parent_r, prompt)]
        old_name = historical / f"{parent_r}-pl-{prompt}.stderr"
        head_lines = old_name.read_text().splitlines()
        row = {k: parent_run[k] for k in ("threads", "prompt_ids", "output_ids", "delivered_hex", "eog",
                                          "prefill_s", "ttft_s", "elapsed_s")}
        row.update(arm=arm, prompt=prompt, round=rnd, verified=verify,
                   started_at=iso(2*i+1), finished_at=iso(2*i+2))
        n = len(row["prompt_ids"])
        launches, apply, native = [], [], []
        if arm == "prefill":
            for first, b in judge.batches(n):
                beats = 174080 + 43*b
                launches.append(dict(backend="physical", first=first, batch=b, rows=4096, outputs=4096*b,
                                     checked=4096*b if verify else 0, flags=0, bytes=beats*16,
                                     act_beats=43*b, weight_beats=174080, result_bytes=32768*b,
                                     result_words=8192*b, cycles=beats+1000, device_ns=2000000,
                                     return_ns=2000000, kernel_ns=4000000, ioctl_ns=4100000,
                                     submit_ns=4200000, audit_ns=2000000 if verify else 0))
            apply = [dict(role=role, positions=n, returned=n*2048, native_skipped=1,
                          act_stride=2560, dst_stride=8192, same_pair=i)
                     for i, role in enumerate(("gate", "up"))]
        else:
            native = [dict(role=role, positions=n, native_skipped=0) for role in ("gate", "up")]
        row.update(pfl_launch=launches, pfl_apply=apply, pfl_native=native)
        extra = [render(mark, v) for mark, values in zip(judge.MARKS[:3], (launches, apply, native), strict=True)
                 for v in values]
        label = f"{rnd}-{prompt}-{arm}" + ("-qualify" if verify else "")
        (out / f"{label}.stderr").write_text("\n".join(head_lines + extra) + "\n")
        records.append(row)
    manifest = {"begin": iso(0), "end": iso(len(records)*2+1), "cpu_khz": "1333333",
                "firmware_sha256": "a"*64, "model_sha256": numeric.MODEL_SHA,
                "software": {"evidence/ollama.json": numeric.sha_file(oracle),
                             "evidence/holdout.json": numeric.sha_file(holdout)}}
    (out / "manifest.json").write_text(json.dumps(manifest))
    (out / "runs.jsonl").write_text("".join(json.dumps(x)+"\n" for x in records))
    return SimpleNamespace(model_evidence=out, ollama=oracle, holdout=holdout,
                           firmware_sha="a"*64, pfl_reference_hz=99999999)


def reject_content(args, name, fixture, modify, expected):
    before = fixture.read_text()
    fixture.write_text(modify(before))
    try:
        judge.audit(args)
    except ValueError as error:
        if expected not in str(error):
            raise
        return {"case": name, "detected": expected}
    finally:
        fixture.write_text(before)
    raise AssertionError(f"Mutation survived: {name}")


def trace_self_test(out):
    # Reduce arithmetic to one row per role while preserving actual binary order
    # and several tiles. Test code injects outputs, never claims a hardware trace.
    row = bytes(680)
    desc = [(0, 8), (8, 4)]
    expected = [5, -7]
    payload = []
    for first, b in desc:
        header = check_trace.TILE.pack(check_trace.MAGIC, first, b, 2)
        data = row * b + check_trace.struct.pack(f"<{2*b}q", *([5]*b + [-7]*b))
        payload.append(header + data)
    path = out / "test_trace.bin"
    path.write_bytes(b"".join(payload))
    with patch.object(check_trace, "ROWS", 1), patch.object(
            check_trace, "scores", side_effect=lambda _act, _weights: iter(expected)):
        report = check_trace.audit(path, [[], []], n=12)
        assert report["checked_results"] == 24
        assert report["tile_batches"] == [8, 4]
        corrupted = bytearray(path.read_bytes())
        corrupted[check_trace.TILE.size + 8*len(row) + 64] ^= 1
        path.write_bytes(corrupted)
        try:
            check_trace.audit(path, [[], []], n=12)
        except ValueError as exc:
            assert "up[0], position 0" in str(exc)
            return {"trace_control_results": 24, "trace_corruption_rejected": str(exc)}
    raise AssertionError("A swapped or corrupted result word passed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("old_head_evidence", type=Path)
    parser.add_argument("ollama", type=Path)
    parser.add_argument("holdout", type=Path)
    p = parser.parse_args()
    with TemporaryDirectory(prefix="offline-pfl-evaluator.") as tmp:
        out = Path(tmp)
        args = shadow(p.old_head_evidence, p.ollama, p.holdout, out)
        control = judge.audit(args)
        old_plan = judge.benchmark_plan()
        new_plan = judge.benchmark_plan(judge.ACQUISITION_PINNED)
        assert old_plan[0] == new_plan[0] == (0, "short", "prefill", True)
        assert old_plan[3:15] == new_plan[1:13]
        assert new_plan[13:15] == [(0, "storage", "prefill", True), (0, "holdout", "prefill", True)]
        assert judge.benchmark_plan("f"*64) == old_plan
        assert new_plan[-2:] == old_plan[-2:]
        check = out / "2-storage-prefill.stderr"
        lines = check.read_text().splitlines()
        indexes = [i for i, line in enumerate(lines) if line.startswith("PFL_LAUNCH ")]
        assert len(indexes) == 4
        def wrong_tail(content):
            edited = content.splitlines()
            edited[indexes[-1]] = edited[indexes[-1]].replace("batch=4", "batch=8")
            return "\n".join(edited) + "\n"
        def mixed_native(content):
            return content + "PFL_NATIVE role=gate positions=28 native_skipped=0\n"
        def short_pio(content):
            return content.replace("result_words=32768 ", "result_words=32767 ")
        def recompute_oracle(content):
            rows = [json.loads(line) for line in content.splitlines()]
            rows[0]["output_ids"][2] ^= 1
            return "\n".join(json.dumps(x) for x in rows)+"\n"
        def broken_head_certificate(content):
            return content.replace("radius_q40=1897154792", "radius_q40=18971547920000")
        def swapped_projection_position(content):
            return content.replace("same_pair=0", "same_pair=1")
        checks = [
            ("wrong_final_tail", check, wrong_tail, "Unexpected hardware tile geometry"),
            ("native_plus_device", check, mixed_native, "hardware-only consumers"),
            ("missing_mmio_word", check, short_pio, "Wrong AXI or MMIO counters"),
            ("altered_token", out / "runs.jsonl", recompute_oracle, "token IDs or delivered bytes"),
            ("false_head_certificate", check, broken_head_certificate, "Uncertified head choice"),
            ("wrong_combined_buffer", check, swapped_projection_position, "did not share one combined result"),
        ]
        result = [reject_content(args, case, file, modify, expected)
                  for case, file, modify, expected in checks]
        numeric.self_test()
        print(json.dumps({"scope": "Evaluator test with synthetic PFL fields layered over archived head telemetry",
                          "control_qualification_cases": control["qualification_cases"],
                          "control_timed_records": control["timed_runs"],
                          "preregistered_schedule_digest_gate": True,
                          "rejected": result, "packed_raw_trace_test": trace_self_test(out)}, indent=2))


if __name__ == "__main__":
    main()
