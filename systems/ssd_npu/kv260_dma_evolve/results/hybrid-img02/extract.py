"""Rebuild compact receipts from the original private, local collection. No devices are opened."""
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def restored(t):
    return (t["firmware"] == "k26-starter-kits.bit.bin" and
            t["overlays"] == ["k26-starter-kits_image_1"] and not any(t["candidate_nodes"].values()))


d = Path(sys.argv[1]).resolve()
b = d / "board/hybrid-img02-launch"
p = d / "physical/head4-body4-prefill-img02"
trial = b / "trial02"
model = trial / "result/model"
spec = importlib.util.spec_from_file_location("hybrid_gate", b / "gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
physical = gate.admit(b / "reports")
assert physical == read(b / "physical-gate.json")
for name, digest in physical["reports"].items():
    report = p / "out" / name
    assert sha(report if report.exists() else b / "reports" / name) == digest
assert len(physical["reports"]) == 16

m = read(trial / "result/COLLECTION.json")
for name, record in m.items():
    file = trial / "result" / name
    assert sha(file) == record["sha256"] and file.stat().st_size == record["bytes"]
for name, h in read(trial / "scoped-root-sha256.json").items():
    assert sha(trial / "scoped-root" / name) == h
replay = read(trial / "replay.json")
assert sha(trial / "result.tgz") == replay["archive_sha256"]
assert replay["physical_gate_sha"] == sha(b / "physical-gate.json")
assert replay["collection_sha256"] == sha(trial / "result/COLLECTION.json")

control_dir = Path(__file__).resolve().parents[2] / "roofline/khh2-libc18-control"
control = list(map(json.loads, (control_dir / "requests.jsonl").read_text().splitlines()))
oracles = {x["prompt"]:x for x in control if x["arm"] == "head" and x["round"] in (0,1)}
original = read(control_dir.parents[2] / "kv260_max_campaign/evidence/replay/holdout.json")
assert oracles["holdout"]["output_ids"] == original["response"]["context"][-16:]
s = read(model / "status.json")
assert s["state"] == "partial" and s["attempting"] == "0-holdout-per_call"
assert s["reason"] == "independent output mismatch" and len(s["completed"]) == 4
complete = []
for row in s["completed"]:
    prompt, mode, label = row["prompt"], row["mode"], row["label"]
    actual = read(model / (label + ".json"))
    assert sha(model / (label + ".json")) == row["stdout_sha"] and sha(model / (label + ".stderr")) == row["stderr_sha"]
    assert row["verify"] and row["round"] == 0 and actual["output_ids"] == oracles[prompt]["output_ids"]
    assert actual["delivered_hex"] == oracles[prompt]["delivered_hex"]
    independent = read(model / (label + ".independent.json"))
    assert independent["kernel_meter"] and (independent["collectives"],independent["children"]) == (2019,8076)
    meter = row["metrics"]["copy_kernel_final"]
    complete.append({"prompt_slot":prompt,"weight_mode":mode,"collectives":2019,"children":8076,
                     "copied_at_stage_B":meter["stage_weight_user_bytes"],
                     "copied_during_commands_B":meter["command_weight_user_bytes"]})
held = read(model / "0-holdout-per_call.json")
expected = oracles["holdout"]["output_ids"]
assert held["prompt_ids"] == oracles["holdout"]["prompt_ids"] and len(held["output_ids"]) == len(expected) == 16
diff = next(i for i,(x,y) in enumerate(zip(expected,held["output_ids"])) if x != y)
assert (diff,expected[diff],held["output_ids"][diff]) == (7,506,496)
# Compare only the first divergent head decision and the scope of the independent sample.
def counters(log, name):
    return [dict(re.findall(r"(\w+)=([\w.-]+)", line)) for line in log.read_text().splitlines()
            if line.startswith(name + " ")]

held_stderr = model / "0-holdout-per_call.stderr"
khh_stderr = b / "khh2-current/collected/result/model/0-head-holdout.stderr"
assert sha(khh_stderr) == oracles["holdout"]["stderr_sha256"]
def decision(log):
    vals = [r for r in counters(log, "KHH_DECISION") if r["phase"] != "warmup"][diff]
    return {k:int(vals[k]) for k in ("first","second","lead_q40","runner_q40","radius_q40")}

samples = counters(held_stderr, "FC_CHECK")
hooks = counters(held_stderr, "KHH_HOOK")
local = {"sampled_matrices":len(samples),"sampled_q40_values":sum(int(x["samples"]) for x in samples),
         "sample_errors":sum(int(x["errors"]) for x in samples),"head_shadows_including_warmup":sum(int(x["checked"]) for x in hooks),
         "head_shadow_errors":sum(int(x["errors"]) for x in hooks),"hybrid":decision(held_stderr),"khh2_cpu_body":decision(khh_stderr)}
assert (local["sampled_matrices"],local["sampled_q40_values"],local["sample_errors"],local["head_shadows_including_warmup"],local["head_shadow_errors"]) == (2142,13068,0,17,0)
assert local["hybrid"]["first"] == 496 and local["khh2_cpu_body"]["first"] == 506
first = read(b / "trial01/terminal.json")["terminal"]
t = read(trial / "terminal.json")["terminal"]
journal = [x["MESSAGE"] for x in t["journal"] if isinstance(x.get("MESSAGE"),str)]
assert restored(t) and restored(first) and "ExecMainStatus=75" in first["state"] and "ExecMainStatus=1" in t["state"]
assert "kv260-head4-body4-prefill: loaded to slot 0" in journal
assert any(s.startswith("[body4] Restored k26-starter-kits.bit.bin") for s in journal)
before, after = [read(trial / "scoped-root" / n) for n in ("before.json","after.json")]
khh = read(b / "khh2-current/replay.json")
assert khh["boot_id"] == before["boot_id"] == after["boot_id"] == t["boot"]
assert before["libc6_arm64"] == after["libc6_arm64"] == "2.35-0ubuntu3.18"
assert before["prefill_workers"] == before["decode_workers"] == 3 and before["poll"] == 0
assert before["worker_cpus"] == [0,1,2]
skew = read(b / "cdc-diagnostic/archived-routed-constraints.json")
out = {"physical_gate_sha256":sha(b / "physical-gate.json"), "physical_job":physical["job"],
       "source_revision":physical["commit"],"source_archive_sha256":physical["source_archive_sha256"],
       "bitstream_sha256":physical["reports"]["image.bit.bin"],"verified_origin_files":len(physical["reports"]),
       "timing_ns":physical["overall_timing_ns"], "domain_slacks_ns":physical["domain_slacks_ns"],
       "resource_usage_and_capacity":physical["resources_used_available"], "fully_routed_nets":physical["routed_nets"],
       "board_programming_observed":True,"same_boot_as_khh2_control":True,"libc":before["libc6_arm64"],
       "first_attempt_prelaunch_exit":75,"second_attempt_exit":1,"completed_shadowed_qualifications":complete,
       "heldout":{"mode":"per_call","first_different_token_one_based":diff+1,"expected_token":expected[diff],
                  "observed_token":held["output_ids"][diff],"request_receipt_sha256":sha(model / "0-holdout-per_call.json")},
       "heldout_localization":local,"qualification":"rejected","timed_cohort_requests":0,"accepted_delivered_tokens_s":None,
       "accepted_post_first_tokens_s":None,"starter_restored":True,
       "collection_sha256":replay["collection_sha256"],"verified_collection_files":len(m),
       "terminal_sha256":sha(trial / "terminal.json"),"replay_sha256":sha(trial / "replay.json"),
       "cdc_constraint_groups":skew["matching_placed_groups"], "routed_skew_check":skew["skew_slack"]}
print(json.dumps(out,indent=2,sort_keys=True))
