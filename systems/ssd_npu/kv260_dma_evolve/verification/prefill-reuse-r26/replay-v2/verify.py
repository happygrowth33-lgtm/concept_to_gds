"""Replay the unchanged R26 scripts in a temporary directory and recover the original timing prefix."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
R26 = HERE.parent
OLD = R26 / "study-original"
V2 = R26 / "study-corrected"
FINAL_SHA = "6a730563f94dd5ab17925e8e4ecc7302e5b8cb84a7093d2fa11afa6e2436c32f"
SCRIPT_SHA = "8a0e657a603d72a8d55d15b146f2700fd3620b18558912e77a4e05ff814e0c90"
RESULT_SHA = "33a3ed71a7ab8bd8a545cb9a723433fa348f33eb66effc4f4ce90d3b5ef51acf"


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(doc):
    return (json.dumps(doc, indent=1)+"\n").encode()


def run_script(script):
    subprocess.run([sys.executable, "-I", "-B", str(script)], cwd=script.parent,
                   stdout=subprocess.DEVNULL, check=True)


def recover_timing(expected):
    complete = (HERE / "final-short-position-timing.csv").read_bytes()
    require(digest(complete) == FINAL_SHA, "Completed selected-source timing changed")
    ends = [i for i in range(len(complete)+1) if digest(complete[:i]) == expected]
    require(len(ends) == 1, "Expected one prefix matching the R26 digest")
    raw = complete[:ends[0]]
    require(raw == (V2 / "position-timing.csv").read_bytes(), "Stored cutoff differs from recovered bytes")
    parsed = list(csv.DictReader(io.StringIO(raw.decode("ascii"))))
    require(raw.endswith(b"\n") and len(parsed) == 14 and [int(r["position"]) for r in parsed]==list(range(14)),
            "Unexpected position range or line ending")
    final = list(csv.DictReader(io.StringIO(complete.decode("ascii"))))
    require([int(r["position"]) for r in final] == list(range(21)) and len(final)==21, "Wrong final position count")
    require(all(int(a["end_cycle"]) == int(b["start_cycle"]) for a,b in zip(final,final[1:])),
            "Timing boundaries are discontinuous")
    return raw, len(complete), int(final[-1]["end_cycle"])-int(final[0]["start_cycle"])


def replay(root, private_result, private_plan):
    original = (V2 / "result-v2.json").read_bytes()
    require(digest(original)==RESULT_SHA and digest((V2 / "study2.py").read_bytes())==SCRIPT_SHA, "V2 source changed")
    published = json.loads(original)
    pins = published["inputs_sha256"]
    raw_prefix, final_size, final_span = recover_timing(pins["position_timing"]["sha256"])
    traces = R26.parent / "hp0-readline-r19/matrix"
    files = {
        "r19_1-1": (traces / "readline-1-1/full.csv").read_bytes(),
        "r19_24-12": (traces / "readline-24-12/full.csv").read_bytes(),
        "khh2": (R26.parents[1] / "roofline/four-port/result.json").read_bytes(),
        "position_timing": raw_prefix, "lane_yosys": (OLD / "lane-yosys.json").read_bytes(),
        "v1_script": (OLD / "study.py").read_bytes(), "v1_readme": (OLD / "README.md").read_bytes(),
    }

    def stage(key, data):
        target = root / pins[key]["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    for key, data in files.items():
        require(digest(data) == pins[key]["sha256"], "Public input mismatch "+key)
        stage(key, data)
    study = root / pins["v1_script"]["path"]
    run_script(study)
    regenerated = json.loads(study.with_name("result.json").read_bytes())
    released = json.loads((OLD / "result-public.json").read_bytes())
    for key in ("r19","khh2"):
        regenerated["inputs"][key] = released["inputs"][key]
    require(regenerated == released, "Regenerated v1 numerical content differs")
    pretty_public = encode(regenerated)
    restored = set()
    if private_result:
        raw = private_result.read_bytes()
        require(digest(raw) == pins["v1_result"]["sha256"], "Private v1 digest mismatch")
        machine = json.loads(raw)
        for key in ("r19","khh2"):
            regenerated["inputs"][key] = machine["inputs"][key]
        require(encode(regenerated) == raw, "Restoring two v1 path fields failed to regenerate original bytes")
        files["v1_result"] = raw
        restored.add("v1_result")
    else:
        files["v1_result"] = pretty_public
    oracle = json.loads((R26.parents[2] / "gemma_board/evidence/ollama.json").read_bytes())["prompts"]["storage"]["response"]
    ids = oracle["context"]
    public_plan = {"prompt_ids": [2]+ids[:-16], "expected_ids": ids[-16:]}
    if private_plan:
        raw = private_plan.read_bytes()
        require(digest(raw)==pins["queue_plan"]["sha256"], "Private queue-plan digest mismatch")
        q = json.loads(raw)
        require(all(q[k]==v for k,v in public_plan.items()), "Private storage inputs differ from public oracle")
        files["queue_plan"] = raw
        restored.add("queue_plan")
    else:
        files["queue_plan"] = encode(public_plan)
    for key in ("v1_result", "queue_plan"):
        stage(key, files[key])
    script = study.with_name("study2.py")
    shutil.copyfile(V2 / "study2.py", script)
    run_script(script)
    result = script.with_name("result-v2.json").read_bytes()
    actual = json.loads(result)
    checked = {}
    for key, item in pins.items():
        actual_hash = digest(files[key])
        require(actual["inputs_sha256"][key] == {"path": item["path"], "sha256": actual_hash},
                "Unchanged study did not identify its staged input "+key)
        same = actual_hash == item["sha256"]
        if key not in ("v1_result","queue_plan") or key in restored:
            require(same, "Expected original input bytes "+key)
        checked[key] = {"sha256":item["sha256"], "supplied_digest_matches":same,
                        "availability": "owner-provided original" if key in restored else
                        "public numerical substitute" if not same else "public original bytes"}
    numerical = {k:v for k,v in actual.items() if k!="inputs_sha256"}
    require(numerical == {k:v for k,v in published.items() if k!="inputs_sha256"}, "V2 numerical output differs")
    require(encode(dict(actual, inputs_sha256=pins)) == original, "Published report reconstruction differs")
    if len(restored)==2:
        require(result == original, "All-input replay was not byte identical")
    row = next(r for r in actual["end_to_end_PL_only_host_overhead_unmeasured"]
               if r["responder"]=="24-12" and r["prompt"]=="short")
    predicted = row["G1_clocks"]
    return {"study2_sha256": SCRIPT_SHA,"published_result_v2_sha256": RESULT_SHA,
            "unchanged_script_output_sha256":digest(result), "original_inputs_verified":sum(x["supplied_digest_matches"] for x in checked.values()),
            "all_numerical_fields_equal": True, "unchanged_script_output_byte_identical": result==original,
            "v1_numerical_replay_matches":True, "v1_original_restored": "v1_result" in restored, "inputs":checked,
            "recovered_prefix":{"prefix_bytes":len(raw_prefix),"complete_bytes":final_size,"positions":[0,13],"last_byte_hex":raw_prefix[-1:].hex()},
            "short_same_model":{"source":"692b0fa99a6774530a119c5d3be207e87f4090b2","read_write_latency_cycles":[24,12],
            "G":1,"original_observed_positions":row["position_sources"]["observed_span"],"original_extrapolated_positions":row["position_sources"]["extrapolated"],
            "r26_prediction_cycles":predicted,"final_measured_request_span_cycles":final_span,"observed_minus_prediction_cycles":final_span-predicted,
            "percent_of_prediction":round(100*(final_span-predicted)/predicted,8),"setup_cycles_excluded":1072}}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-v1-result",type=Path)
    parser.add_argument("--private-queue-plan",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as scratch:
        report = replay(Path(scratch), args.private_v1_result, args.private_queue_plan)
    print(json.dumps(report,indent=2))
