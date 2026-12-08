"""Verify archived board and offline outcomes using the original local logs."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
FIELDS = ("first", "second", "lead_q40", "runner_q40")
PROBE_FIELDS = ("q40_first", "q40_second", "lead_q40", "runner_q40")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def named_fields(line):
    return dict(re.findall(r"(\w+)=(\S+)", line))


def check_heads(board_rows, probe_rows):
    assert len(board_rows) == len(probe_rows)
    for actual, predicted in zip(board_rows, probe_rows):
        assert [int(actual[key]) for key in FIELDS] == [predicted[key] for key in PROBE_FIELDS]


def verify(board, probe):
    summary = json.loads((HERE / "heldout-diag02.json").read_text())
    physical = summary["physical"]
    offline = summary["independent_offline_reproduction"]
    trial = board / "trial02"
    diagnostic = board / "heldout-diag02"
    ref = json.loads((trial / "diag-launch-retry02/reference.json").read_text())["controls"]

    for label, sha in physical["receipt_sha256"].items():
        path = {"original_qualification_mismatch": trial / "mismatch.json",
                "current_boot_incumbent": board / "khh2-current/replay.json"}.get(label, diagnostic / label)
        assert digest(path) == sha, label
    # These two summary files were updated after the physical receipt was signed.
    # Verify the later files against their own pins and score the original raw logs below.
    summary_updates = {
        "summary.json": "8852f8ba9b4d5067842c560db1b76483f5a7153fe16cfc1bf5f4939a4131d179",
        "summary.py": "e46f5505c8873a1ac16d2420cedf30bdf2b4b67ba90ab62b6f91b99b4381c26c",
    }
    for name, sha in offline["sha256"].items():
        assert digest(probe / name) in {sha, summary_updates.get(name)}, name
    assert digest(probe / "DIAG02.md") == digest(HERE / "DIAG02.md")
    terminal = json.loads((diagnostic / "terminal.json").read_text())["terminal"]
    assert terminal["overlays"] == ["k26-starter-kits_image_1"]
    assert len(terminal["candidate_nodes"]) == 6 and not any(terminal["candidate_nodes"].values())

    runs = probe / "runs"
    matched_heads = matched_inputs = delivered = 0
    differences = {}
    for arm, mode in {"none": "native", "multi": "q40-multi", "b1": "q40-b1", "all": "q40-multi-b1"}.items():
        prefix = f"gcc-holdout-{mode}"
        predicted = records(runs / (prefix + ".jsonl"))
        lines = (diagnostic / "result" / (arm + ".stderr")).read_text().splitlines()
        heads = [named_fields(line) for line in lines if line.startswith("KHH_DECISION ")]
        body = [named_fields(line) for line in lines if line.startswith("FC_DIAG_BODY ")]
        with gzip.open(runs / (prefix + ".body.gz"), "rt") as stream:
            probe_body = [named_fields(line) for line in stream]
        out = json.loads((diagnostic / "result" / (arm + ".json")).read_text())
        q = physical["arms"][arm]
        assert len(heads) == 17 and len(body) == len(probe_body) == 2142
        assert [x["index"] for x in predicted] == list(range(-1, 16))
        check_heads(heads, predicted)
        assert out["output_ids"] == [x["chosen"] for x in predicted[1:]]
        control = ref["all" if arm == "all" else "none"]
        for field in ("output_ids", "delivered_hex"):
            assert out[field] == control[field]
        assert out["output_ids"][7] == q["token8"]["output_id"]
        assert [i for i,x in enumerate(heads) if int(x["token"]) == -1] == ([8] if arm == "multi" else [])
        if arm == "multi":
            assert int(heads[8]["lead_q40"])-int(heads[8]["runner_q40"]) <= 2*int(heads[8]["radius_q40"])
        missed = []
        for i, (a, b) in enumerate(zip(body, probe_body)):
            assert all(a[k] == b[k] for k in ("tensor", "B", "selected", "first"))
            if a["act_fnv"] != b["act_fnv"]:
                missed.append(i)
                assert i + 1 < len(body) and body[i+1]["act_fnv"] == probe_body[i+1]["act_fnv"]
        assert len(body) - len(missed) == offline["four_arm_comparison"]["matching_fingerprints_by_arm"][arm]
        differences[arm] = missed
        matched_inputs += len(body) - len(missed)
        matched_heads += len(heads)
        delivered += len(out["output_ids"])

    original_steps = 0
    logs = json.loads((probe / "summary.json").read_text())["board_files_sha256"]
    for name, sha in logs.items():
        path = trial / "result/model" / (name + ".stderr")
        assert digest(path) == sha
        actual = [named_fields(x) for x in path.read_text().splitlines() if x.startswith("KHH_DECISION ")][1:]
        predicted = records(runs / ("gcc-" + name.split("-")[1] + "-q40-all.jsonl"))[1:]
        assert len(actual) == 16
        check_heads(actual, predicted)
        assert [int(x["token"]) for x in actual] == [x["chosen"] for x in predicted]
        original_steps += len(actual)

    native = records(runs / "gcc-holdout-native.jsonl")[1:]
    exact = records(runs / "gcc-holdout-exact-all.jsonl")[1:]
    assert len(native) == 16 and exact == native
    counts = named_fields((runs / "gcc-holdout-exact-all.count").read_text())
    assert [int(counts[k]) for k in ("projections_replaced","values","changed")] == [2016,4144896,0]
    assert (original_steps, matched_heads, delivered, matched_inputs) == (80,68,64,8564)
    return {"original_generated_decisions": original_steps, "four_arm_top_two_matches": matched_heads,
            "four_arm_delivered_ids_matching_host": delivered, "matching_input_fingerprints": matched_inputs,
            "total_input_fingerprints": 8568, "differing_fingerprint_rows_zero_based": differences,
            "offline_exact_values_compared": int(counts["values"]), "offline_exact_values_changed": int(counts["changed"]),
            "offline_exact_vs_native_equal_generation_records": len(native)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path, help="Original hybrid-img02-launch directory")
    parser.add_argument("probe", type=Path, help="Original holdout-q40 directory")
    args = parser.parse_args()
    print(json.dumps(verify(args.board, args.probe), indent=2))
