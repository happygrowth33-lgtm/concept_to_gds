"""Reconstruct archived R19 intervals and compute explicitly conditional scenarios."""
import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
MATRIX = HERE.parent / "hp0-readline-r19/matrix"
BOARD = HERE.parents[1] / "roofline/four-port"
ORACLE = HERE.parents[2] / "gemma_board/evidence/ollama.json"
PROFILES = {
    "1-1": "3fee6944d728a3a7127304ea2b5d4c6c2ab1c17289d3091dba2ccba4152edf34",
    "24-12": "1fc0746416ccb116065750078787041e8938e068817adc4417e736795f83193b",
}
PROMPTS = {"short": 6, "storage": 28}
SYS_HZ = 125_000_000


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text())


def board_facts():
    assert digest(ORACLE) == "7b613736c5a13d3abbb8983e87661b55bb9f404a45558d3c5c19fea908593957"
    assert digest(BOARD / "result.json") == "c28e3a6808084a948679c2d447af4cecdb435734f166ca26505393d14f58784c"
    assert digest(BOARD / "device.json") == "18559a236aee6ba1c42d5887982c25e2c942112f77a00178a318c8285fbdba3d"
    runs = BOARD / "model/runs.jsonl"
    assert digest(runs) == "b96621daee4153ada7f3772c2b71bd4fc5923197504bc79f5ba9503e67294615"
    records = [r for r in map(json.loads, runs.read_text().splitlines()) if r["arm"] == "head" and r["round"] in (1, 2, 3)]
    for name, n in PROMPTS.items():
        ref = load(ORACLE)["prompts"][name]["response"]
        assert (ref["prompt_eval_count"], ref["eval_count"], ref["done_reason"]) == (n, 16, "length")
        matches = [r for r in records if r["prompt"] == name]
        assert len(matches) == 3
        for r in matches:
            assert len(r["prompt_ids"]) == n and len(r["output_ids"]) == 16 and not r["eog"]
            assert r["prompt_ids"] + r["output_ids"] == [2] + ref["context"]
            assert bytes.fromhex(r["delivered_hex"]).decode() == ref["response"]
    device = load(BOARD / "device.json")
    service = device["bytes"] * device["clock_hz_from_pl0_and_mmcm"] / device["cycles"]
    assert math.isclose(service / 1e9, device["active_fabric_GBps"])
    measured = sorted(load(BOARD / "result.json")["arms"]["head"]["rounds"], key=lambda r: r["rate"])[1]
    return {"oracle_sha256": digest(ORACLE), "prompt_counts": PROMPTS, "output_tokens_each": 16,
            "positions_per_request": [21, 43], "head_calls_per_request": 16,
            "physical_khh2_median_rate_round": measured, "physical_khh2_active_bytes_per_s": service}


def interval(command_sum, count, gather):
    edges = command_sum + 2 * (count - 1) + 3
    return 8 + ((edges + 1025) // 1026) * 1026 + 2 * (5 + int(gather))


def read_trace(profile):
    run = MATRIX / ("readline-" + profile)
    path = run / "full.csv"
    assert digest(path) == PROFILES[profile] == load(run / "score.json")["hashes"]["full.csv"]
    body, tail = defaultdict(list), defaultdict(list)
    ffn = Counter()
    with path.open() as stream:
        for raw in csv.reader(stream):
            kind = raw[0]
            if kind == "ffn":
                ffn[int(raw[1])] += sum(map(int, raw[5:17]))
            if kind != "retire":
                continue
            p, pc, op, _, _, rd, _, _, _, cycles = map(int, raw[1:])
            if pc:
                (body if pc <= 542 else tail)[p].append((pc, op, rd, cycles))
    assert len(body) == 7 and set(tail) == {5, 6}
    assert all([x[1] for x in rows] == [4, 5, 14] for rows in tail.values())
    assert all(len(rows) == 542 for rows in body.values())
    assert list(ffn.values()) == [75_202_560] * 7
    origins = []
    for p in range(7):
        rows = body[p] + tail.get(p, [])
        counter = Counter()
        for pc, op, rd, cycles in rows:
            counter[op] += cycles
        origins.append({"position": p, "body": sum(c for _, _, _, c in body[p]),
                        "op11": counter[11], "op14": counter[14], "op16": counter[16], "op17": counter[17],
                        "gather_tail": sum(c for _, _, _, c in tail.get(p, [])),
                        "mmio": interval(sum(counter.values()), len(rows), p >= 5)})
    receipt = load(run / "score.json")["mmio_interval_reconstruction"]
    assert [r["mmio"] for r in origins] == receipt["token_call_clocks_by_position"]
    growth = origins[6]["op11"] - origins[5]["op11"]
    assert all(origins[i]["op11"] - origins[i - 1]["op11"] == growth for i in range(2, 7))
    return body, tail, origins, growth, ffn[0]


def rates(per_prompt):
    return {"delivered_tok_s": 32 / sum(x["total_s"] for x in per_prompt.values()),
            "post_first_tok_s": 30 / sum(x["tail_s"] for x in per_prompt.values()),
            "prompts": per_prompt}


def run_model(profile, service):
    body, tails, origins, growth, ffn = read_trace(profile)
    arena = load(HERE.parent / "resident-readline-r25/binding/profile.json")["arenas"][0]
    assert arena["name"] == "projections" and arena["bytes"] == 106_536_960
    weights = {"op16": arena["bytes"] - ffn, "op17": ffn, "op16_and_17": arena["bytes"]}
    all_positions = {}
    for name, n in PROMPTS.items():
        positions = []
        for p in range(n + 15):
            gather = p >= n - 1
            tail = tails.get(p, tails[6]) if gather else []
            rows = body[min(p, 6)] + tail
            extra = max(0, p - 6) * growth
            command_clocks = sum(r[-1] for r in rows) + extra
            measured_or_modeled = interval(command_clocks, len(rows), gather)
            positions.append((rows, measured_or_modeled))
        assert sum(sum(op == 14 for _, op, _, _ in r) for r, _ in positions) == 16
        all_positions[name] = positions

    partial_check = None
    if profile == "24-12":
        sample = HERE / "study-corrected/position-timing.csv"
        assert digest(sample) == "3407abc8c318d92a36e2e6a9ab5cd5fdfd90633e31b7581d3ccdb7937e0a0b54"
        with sample.open() as stream:
            partial = list(csv.DictReader(stream))
        assert [int(r["position"]) for r in partial] == list(range(14))
        errors = [int(r["end_cycle"]) - int(r["start_cycle"]) - modeled
                  for r, (_, modeled) in zip(partial, all_positions["short"])]
        assert errors == [0] * 14
        partial_check = {"snapshot_sha256": digest(sample), "calibration_positions": [0, 6],
                         "held_out_positions": [7, 13], "observed_minus_modeled_clocks": errors}

    def scenario(saved):
        per_prompt = {}
        for name, positions in all_positions.items():
            n = PROMPTS[name]
            seconds = [(clocks - saved(name, p, rows)) / SYS_HZ for p, (rows, clocks) in enumerate(positions)]
            per_prompt[name] = {"total_s": sum(seconds), "tail_s": sum(seconds[n:]),
                                "first_output_s": sum(seconds[:n]), "positions": len(seconds)}
        return rates(per_prompt)

    base = scenario(lambda name, p, rows: 0)
    scenarios = {}
    for g in (2, 4, 8):
        by_scope = {}
        for scope, stream_bytes in weights.items():
            def save(name, p, rows):
                return stream_bytes / 64 if p < PROMPTS[name] and p % g else 0
            by_scope[scope] = scenario(save)
        scenarios[g] = by_scope
    clocks = {}
    for mhz in (125, 166.7, 200):
        trials = {}
        for label, eligible in [("fixed", set()), ("head_only", {14}), ("head_and_body_streams", {14, 16, 17})]:
            def savings(name, p, rows):
                # Keep all sys and polling cycles fixed. Bound each eligible command
                # independently by an empirical read-service scenario from another image.
                return sum(max(0, c - max(c * 125 / mhz, rd / service * SYS_HZ))
                           for _, op, rd, c in rows if op in eligible)
            trials[label] = scenario(savings)
        clocks[mhz] = trials

    return {"trace_sha256": PROFILES[profile], "observed_positions": origins,
            "extra_op11_clocks_per_position_after_pos6": growth, "weight_bytes_per_body": weights,
            "short_partial_trace_check": partial_check, "baseline": base, "reuse_by_group_and_coverage": scenarios,
            "frequency_by_MHz_and_eligible_scope": clocks}


def check_bounded_fixtures():
    pair = load(HERE / "four-port-op16.json")
    assert digest(HERE / "four-port-op16.json") == "ae1bcb45add277d9b4706c6502a82f39a233c080e9e28075672bdd3a205759ac"
    assert pair["last_word_mutation_rejected"]
    for run in pair["runs"]:
        ports = run["read_ports"]
        assert len(ports) == 4 and run["a53_output_words_pass"] == 4096
        assert 16 * sum(p["r"] - p["activation_r"] for p in ports) == run["weight_bytes"]
        assert run["weight_bytes"] == (1 if run["pair"] else 2) * 1_392_640
        assert run["activation_bytes"] == 1376 and run["output_bytes"] == 16_384
        assert run["elapsed"] == max(run["retire0"], run["retire1"]) - run["issue0"]
    assert [(r["pair"], r["stalls"], r["elapsed"]) for r in pair["runs"]] == [
        (0, 0, 53275), (1, 0, 28654), (0, 1, 53649), (1, 1, 29023)]
    area = load(HERE / "four-port-area.json")["points"]
    assert area["1"]["preserved_macro_estimate"]["raw_lut1_6"] - area["0"]["preserved_macro_estimate"]["raw_lut1_6"] == 39420
    context = load(HERE / "four-lane-contexts.json")
    assert [r["elapsed"] for r in context["runs"]] == [31735, 32103]
    for run in context["runs"]:
        assert run["a53_output_words_pass"] == 4096 and run["weight_bytes"] == 1_392_640
        assert (len(run["lanes"]), len(run["read_ports"])) == (4, 4)
        assert sum(r["pairs"] for r in run["lanes"]) == 2048
        assert run["activation_bytes"] == 1376 and run["output_bytes"] == 16_384
    dot_area = load(HERE / "four-lane-dot-area.json")["points"]
    assert dot_area["op16_context_dot"]["raw_lut1_6"] - dot_area["gemma_q8_exact"]["raw_lut1_6"] == 758
    assert dot_area["gemma_q8_exact"]["dsp48e2"] == dot_area["op16_context_dot"]["dsp48e2"] == 42
    pair_area = load(HERE / "slice/evidence/area.json")["results"]
    assert [r["logic_LUT"] for r in pair_area] == [8062, 8169]
    lanes = load(HERE / "slice/evidence/simulation.json")["results"]
    assert [r["cycles"] for r in lanes] == [3012, 3877, 2052, 2666]
    protocol = load(HERE / "slice/evidence/protocol.json")
    assert all(r["status"] == "PASS" and r["depth"] == 5 for r in protocol.values())


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--check", action="store_true")
    check = args.parse_args().check
    check_bounded_fixtures()
    board = board_facts()
    result = {"board": board, "profiles": {p: run_model(p, board["physical_khh2_active_bytes_per_s"])
                                           for p in PROFILES}}
    content = json.dumps(result, indent=2) + "\n"
    if check:
        assert content == (HERE / "audit.json").read_text()
        print("PASS oracle, intervals, 16 heads, conditional reuse, frequency models")
    else:
        print(content, end="")


if __name__ == "__main__":
    main()
