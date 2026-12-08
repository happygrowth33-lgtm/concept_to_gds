"""Recompute signed R49 deadlines, logged transaction exposure and modeled nibble timing."""
import csv
import gzip
import io
import json
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from matrix import SHORT, STORAGE, file_at
sys.path.insert(0, str(HERE / "transaction-model"))
from schedule import BASE_CLOCK, Scenario, test


def load(path):
    return json.loads(path.read_bytes())


def budget():
    control = HERE.parents[1] / "roofline/khh2-libc18-control/requests.jsonl"
    rows = [json.loads(line) for line in control.read_text().splitlines()]
    pairs = [[r for r in rows if r["arm"] == "head" and r["round"] == i] for i in (1, 2, 3)]
    assert all(len(p) == 2 and all(r["quiet"] for r in p) for p in pairs)
    observed = [sum(r["elapsed_s"] for r in p) for p in pairs]
    observed_tail = [sum(r["elapsed_s"] - r["ttft_s"] for r in p) for p in pairs]
    assert median(observed) == observed[2]
    phases = load(HERE / "provenance.json")["khh2_median_round_ioctl"]
    for r in pairs[2]:
        assert phases[r["prompt"]]["log_sha256"] == r["stderr_sha256"]
    head_ioctl = sum(sum(r["phase_ioctl_ns"].values()) for r in phases.values()) / 1e9
    all_b = local_b = local_ar = tail_b = 0
    for rev, prompt, length in [(SHORT, "short", 6), (STORAGE, "storage", 28)]:
        raw = gzip.decompress(file_at(rev, prompt, "axi.csv.gz"))
        for row in csv.DictReader(io.StringIO(raw.decode())):
            if row["hp"] != "0":
                continue
            aw, b, ar = (int(row[name]) for name in ("aw", "b", "ar"))
            assert aw == b and (not b or int(row["wpeak"]) == 1)
            all_b += b
            if int(row["position"]) >= length:
                tail_b += b
            if 2 <= int(row["op"]) <= 13:
                assert not ar or int(row["rpeak"]) == 1
                local_b += b
                local_ar += ar
    joint = load(HERE.parent / "matrix.json")["img03_short_storage_rtl"]
    elapsed = joint["prompt_to_final"]["summed_mmio_clocks"] / BASE_CLOCK
    tail = joint["post_first"]["summed_mmio_clocks"] / BASE_CLOCK
    head = 32 * 3145849 / BASE_CLOCK
    control_s = median(observed)
    assert (all_b, local_b, local_ar, tail_b) == (2761856, 2711136, 416047, 1297680)
    return {
        "control_joint_elapsed_s_by_round": observed, "control_joint_post_first_s_by_round": observed_tail,
        "scalar_mmio_s": elapsed, "scalar_mmio_post_first_s": tail,
        "control_elapsed_minus_scalar_ms": 1000*(control_s-elapsed),
        "fastest_control_elapsed_minus_scalar_ms": 1000*(min(observed)-elapsed),
        "control_elapsed_div_1p03_minus_scalar_ms": 1000*(control_s/1.03-elapsed),
        "control_tail_minus_scalar_tail_ms": 1000*(median(observed_tail)-tail),
        "scalar_head_minus_control_head_ioctl_ms": 1000*(head-head_ioctl),
        "scalar_other_minus_control_other_including_host_ms": 1000*((elapsed-head)-(control_s-head_ioctl)),
        "all_HP0_B": all_b, "local_HP0_B": local_b, "local_HP0_AR": local_ar, "tail_HP0_B": tail_b,
        "if_fully_exposed_extra_ms_per_added_clock": {
            "all_HP0_B": 1000*all_b/BASE_CLOCK, "local_HP0_B": 1000*local_b/BASE_CLOCK,
            "local_HP0_AR": 1000*local_ar/BASE_CLOCK}}


def project():
    test()
    records = load(HERE / "transaction-model/timing-inputs.json")
    rtl = load(HERE.parent / "matrix.json")["img03_short_storage_rtl"]
    raw = load(HERE / "lane-rows.json")
    u = [r for r in raw if r["lane"] == "u"]
    assert sum(r["rows"] for r in u) == 589824
    assert all(all(r[k] == 0 for k in ("mismatches", "best_mismatch", "oracle_u_below_f", "fault", "timeout")) for r in u)
    fixed = {r["cycles"] - r["first_weight_cycle"] for r in u if r["gap"] == 0}
    stressed = {r["cycles"] - r["first_weight_cycle"] for r in u if r["gap"] > 0}
    assert fixed == {1835012} and stressed == {2397935}
    rows = []
    for mhz, gbps in [(125, 6), (125, 12), (200, 6), (200, 12)]:
        for kind, clocks, startup in [("line_rate",28,4), ("injected_stalls",2397935/65536,0)]:
            model = Scenario(mhz, gbps, clocks, startup)
            embedding = Scenario(125, gbps, clocks, startup)
            result = {"head_MHz":mhz, "GB_s":gbps, "lane":kind}
            for k, phase, first in [("full", "prompt_to_final",0),("post","post_first",1)]:
                scalar = rtl[phase]["summed_mmio_clocks"] / BASE_CLOCK
                duration = scalar
                for sample in records.values():
                    spec = sample["embedding"][k]
                    duration += (20*spec["inputs"] + spec["extra_embedding_lines"] *
                                 (embedding.line_cycles+embedding.first_r)) / BASE_CLOCK
                    for group in sample["head"][first:]:
                        duration += sum(model.head(group).values()) / model.hz - 3145849/BASE_CLOCK
                result[phase+"_device_tokens_s"] = rtl[phase]["tokens"]/duration
                result[phase+"_gain_vs_scalar"] = scalar/duration-1
            rows.append(result)
    return rows


if __name__ == "__main__":
    print(json.dumps({"r49":budget(), "modeled_nibble_cases":project()}, indent=2))
