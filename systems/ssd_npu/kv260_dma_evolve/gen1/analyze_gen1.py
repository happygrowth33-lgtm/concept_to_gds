"""Analyze one complete frozen Gen1 runs.jsonl cohort; JSON on stdout, invalid input exits 1."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, median, stdev

ARMS = ("native", "mmio", "dma")
PROMPTS = {"short": 6, "storage": 28, "holdout": 19}
# Prior accepted board/baseline/model/runs.jsonl, before Gen1, canonical JSON of
# [prompt_ids, output_ids, delivered_hex]. Same independent Ollama oracle as runner.
GOLD = {
    "short": "f63860a98d2bf3d80260a9a8d27d24c091192a78d0c0261aca76b03ab0124568",
    "storage": "5ad5baa4e4d842e7637e499e96e9a335ec66462f7af615b86d759eb3a20eee7e",
    "holdout": "e97d394d116cf849d62d7993a8fa4f7e025197cf52fbd2d5f8a7a01d96bec1cf",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def schedule():
    yield 0, "short", "dma", True
    for rnd in range(1, 7):
        for i, name in enumerate(("short", "storage")):
            start = (rnd - 1 + i) % 3
            order = ARMS[start:] + ARMS[:start]
            for arm in (order if rnd <= 3 else reversed(order)):
                yield rnd, name, arm, False
    for name in ("storage", "holdout"):
        yield 0, name, "dma", True
    for arm in ARMS:
        yield 0, "holdout", arm, False


def quiet_check(noise):
    fractions = []
    require(noise["interval_s"] >= .75, "missing 0.75s noise sampling window")
    for cpu in ("cpu0", "cpu1", "cpu2"):
        total, idle = [end - start for start, end in
                       zip(noise["ticks_before"][cpu], noise["ticks_after"][cpu], strict=True)]
        require(0 <= idle <= total and total > 0, "invalid CPU ticks")
        fractions.append((total-idle)/total)
        require(math.isclose(fractions[-1], noise["busy_fraction"][cpu]), "CPU busy fraction")
    require(math.isclose(sum(fractions), noise["busy_cores_0_2"]), "total CPU utilization")
    quiet = sum(fractions) <= .15 and max(fractions) <= .15
    require(quiet is noise["quiet"], "noise flag disagrees with ticks")
    return quiet


def check_output(r):
    prompt = r["prompt"]
    oracle = [r[k] for k in ("prompt_ids", "output_ids", "delivered_hex")]
    require(hashlib.sha256(json.dumps(oracle,separators=(",", ":")).encode()).hexdigest() == GOLD[prompt],
            "frozen prompt IDs, output IDs or delivered bytes differ")
    require(r["exact"] is True and r["eog"] is False and r["threads"] == 3 and
            r["pool"] == "pinned" and r["poll"] == 0, "invalid request configuration")
    require(0 < r["prefill_s"] <= r["ttft_s"] < r["elapsed_s"] < math.inf, "invalid time boundary")
    phases = ("warmup", "prefill", "decode")
    require(set(r["head_dma"]) == set(r["head_decision"]) == set(phases), "head phases")
    decisions = r["head_token_decisions"]
    require([d["phase"] for d in decisions] == ["warmup", "prefill"] + ["decode"]*15 and
            [d["token"] for d in decisions[1:]] == r["output_ids"], "head decisions")
    for phase, count in zip(phases, (1, 1, 15)):
        d, cert = r["head_dma"][phase], r["head_decision"][phase]
        require(d["phase"] == cert["phase"] == phase and d["calls"] == cert["certified"] ==
                cert["calls"] == count and cert["errors"] == cert["fallback"] == 0 and
                d["bytes"] == 178259296*count and d["rows"] == 262144*count and
                d["cycles"] >= count, "invalid head receipt")


def read_counters(item, fields):
    output = {}
    for k in fields.split():
        v = item[k]
        require(type(v) is int and v >= 0, f"invalid counter {k}")
        output[k] = v
    return output


def prefill(r):
    """One operation spans both gate/up. Keep role envelopes and CPU time separate."""
    arm = r["arm"]
    n = PROMPTS[r["prompt"]]
    launches, returns = r["pfl_launch"], r["pfl_return"]
    roles = r["pfl_roles"]
    apply = r["pfl_apply"]
    if arm == "native":
        require(not any((launches, returns, apply, roles)), "unexpected PFL operation in native arm")
        require(sorted((v["role"], v["positions"], v["native_skipped"]) for v in r["pfl_native"]) ==
                [("gate", n, 0), ("up", n, 0)], "native execution marker")
        return {}
    require(not r["pfl_native"] and sorted(v["role"] for v in roles) == ["gate", "up"] and
            sorted(v["role"] for v in apply) == ["gate", "up"] and
            [v["same_pair"] for v in apply] == [0, 1], "gate/up role reuse")
    require(all(v["positions"] == n and v["native_skipped"] == 1 and v["returned"] == 2048*n
                for v in apply), "gate/up application shape")
    starts = list(range(0, n, 8))
    require([x["first"] for x in launches] == [x["first"] for x in returns] == starts,
            "physical tile sequence")
    envelopes = Counter()
    counters = Counter()
    exclusive = Counter()
    tiles = []
    for first, x, y in zip(starts, launches, returns):
        b = min(8, n-first)
        results = b*4096
        payload = results*8
        pio = 2*results if arm == "mmio" else 0
        require(x["backend"] == "physical" and (x["batch"], x["rows"], x["outputs"], x["checked"],
                x["flags"]) == (b, 4096, results, results if r["verified"] else 0, 0), "tile geometry")
        require((x["bytes"], x["act_beats"], x["weight_beats"], x["result_bytes"], x["result_words"]) ==
                (688*b+4096*680, 43*b, 4096*680//16, payload, pio), "launch shape/accounting")
        require((y["batch"], y["transport"], y["write_fault"], y["pio_words"], y["write_bytes"]) ==
                (b, arm, 0, pio, payload if arm == "dma" else 0), "mismatched result transport")
        require((payload//256 <= y["b_responses"] <= payload//16) if arm=="dma" else y["b_responses"] == 0,
                "invalid write response count")
        require(x["cycles"] >= x["act_beats"] + x["weight_beats"], "impossible single-port input rate")
        require(first == 0 or x["quant_ns"] == 0, "duplicate projection quantization")
        counters.update(read_counters(x, "bytes result_bytes cycles outputs checked"))
        counters.update(read_counters(y, "write_bytes b_responses pio_words write_fault"))
        counters["launches"] += 1
        a = read_counters(x, "submit_ns ioctl_ns kernel_ns device_ns return_ns stage_ns pack_ns quant_ns audit_ns convert_ns")
        a.update(read_counters(y, "out_copy_ns init_ns input_prep_ns input_cpu_ns"))
        require(a["device_ns"] > 0, "empty command time")
        envelopes.update({k: a[k] for k in ("submit_ns","ioctl_ns","kernel_ns","input_prep_ns","input_cpu_ns")})
        components = {k: a[k] for k in ("quant_ns","audit_ns","convert_ns","stage_ns","pack_ns",
                                         "init_ns","device_ns","return_ns","out_copy_ns")}
        components.update(
            prep_other_ns=a["input_prep_ns"]-a["init_ns"]-a["stage_ns"]-a["pack_ns"],
            kernel_other_ns=a["kernel_ns"]-a["device_ns"]-a["return_ns"]-a["out_copy_ns"],
            ioctl_other_ns=a["ioctl_ns"]-a["kernel_ns"],
            submit_other_ns=a["submit_ns"]-a["input_prep_ns"]-a["ioctl_ns"])
        require(min(components.values()) >= 0, "inconsistent nested time boundary")
        exclusive.update(components)
        tiles.append({"first":first, "batch":b, "input_bytes":x["bytes"], "output_bytes":payload,
                      "cycles":x["cycles"], "pio_words":pio, "dma_written_bytes":y["write_bytes"],
                      "write_responses":y["b_responses"], "nonoverlap_wall_ns":components,
                      "inclusive_and_cpu_ns":{k:a[k] for k in ("kernel_ns","ioctl_ns","submit_ns",
                                                              "input_prep_ns","input_cpu_ns")}})
    for role in roles:
        require(role["positions"] == n and role["wall_ns"] >= role["publish_ns"] >= 0, "role time")
        exclusive["publish_ns"] += role["publish_ns"]
        envelopes[role["role"]+"_wall_ns"] = role["wall_ns"]
    return {"physical": dict(counters), "nonoverlap_wall_ns": dict(exclusive),
            "inclusive_and_cpu_ns": dict(envelopes), "per_tile":tiles}


def metrics(r):
    return {"app_tps": 16/r["elapsed_s"], "tail_tps": 15/(r["elapsed_s"]-r["ttft_s"]),
            "ttft_s": r["ttft_s"], "prefill_s": r["prefill_s"], "elapsed_s": r["elapsed_s"]}


def medians(samples):
    return {k: median(s[k] for s in samples) for k in samples[0]}


def analyze(records):
    expected = list(schedule())
    require(len(records) == len(expected) == 42, "require all 42 campaign receipts")
    timed = {}
    audit = []
    physical = []
    noise = []
    timing = defaultdict(list)
    for line, (r, key) in enumerate(zip(records, expected), 1):
        try:
            rnd, prompt, arm, verify = key
            require(type(r["round"]) is int and (r["round"],r["prompt"],r["arm"]) == key[:3]
                    and r["verified"] is verify, "case missing, extra or out of schedule")
            check_output(r)
            quiet = quiet_check(r["host_before"])
            stats = prefill(r)
            noise.append(dict(line=line, round=rnd, prompt=prompt, arm=arm, quiet=quiet,
                              busy_cores_0_2=r["host_before"]["busy_cores_0_2"]))
            if stats:
                physical.append({"raw_line":line,"round":rnd,"prompt":prompt,"arm":arm,
                                 "qualification":verify,"tiles":stats["per_tile"]})
            if rnd:
                timed[rnd,prompt,arm] = r
                if stats:
                    timing[prompt,arm].append(stats)
            else:
                audit.append(dict(prompt=prompt, arm=arm, qualification=verify, exact=True,
                                  application=metrics(r), physical_totals=stats.get("physical",{})))
        except (ValueError, KeyError, TypeError, ArithmeticError) as e:
            raise ValueError(f"line {line}, expected {key}: {e}") from e
    arms = {}
    for arm in ARMS:
        rounds = []
        for rnd in range(1,7):
            pair = [timed[rnd,p,arm] for p in ("short", "storage")]
            rounds.append(dict(round=rnd, app_tps=32/sum(x["elapsed_s"] for x in pair),
                               tail_tps=30/sum(x["elapsed_s"]-x["ttft_s"] for x in pair)))
        arms[arm] = {"rounds":rounds, "median_app_tps":median(x["app_tps"] for x in rounds),
                     "median_tail_tps":median(x["tail_tps"] for x in rounds),
                     "by_prompt":{p:medians([metrics(timed[i,p,arm]) for i in range(1,7)])
                                  for p in ("short","storage")}}
    gains = {}
    for control in ("native","mmio"):
        diffs = [z["app_tps"]/x["app_tps"]-1 for z,x in zip(arms["dma"]["rounds"],arms[control]["rounds"])]
        wins = sum(x > 0 for x in diffs)
        passed = wins == 6 and 1+median(diffs) >= 1.03
        gains[control] = {"fraction_by_round":diffs,"median_fraction":median(diffs),"wins":wins,"pass":passed}
    fastest = max(arms[a]["median_app_tps"] for a in gains)
    best = [a for a in gains if arms[a]["median_app_tps"] == fastest]
    base = [r["app_tps"] for r in arms["native"]["rounds"]]
    quiet_by_round = {i: all(x["quiet"] for x in noise if x["round"]==i) for i in range(1,7)}
    return {"schema":"kv260-gen1-score-v1", "receipt_count":42, "timed_count":36, "round_count":6,
            "arms":arms, "dma_paired_gains":gains, "fastest_in_cohort_control":best,
            "rate_gate_pass_over_fastest":all(gains[a]["pass"] for a in best),
            "native_rate_dispersion":{"min":min(base),"max":max(base),"mad":median(abs(x-median(base)) for x in base),
                                      "sample_sd":stdev(base),"sample_cv":stdev(base)/mean(base)},
            "prefill_per_request_median":{p:{a:{k:medians([v[k] for v in timing[p,a]])
                        for k in ("physical","nonoverlap_wall_ns","inclusive_and_cpu_ns")} for a in ("mmio","dma")}
                        for p in ("short","storage")},
            "noise":{"all_42_quiet":all(x["quiet"] for x in noise), "all_timed_quiet":all(quiet_by_round.values()),
                     "quiet_by_round":quiet_by_round,"windows":noise,"removed":0},
            "physical_operations":physical,"outside_timing":audit,
            "scope":"Rate gate assumes both in-cohort controls eligible. Signed fixture, independent trace, image, clock and host environment attestations require external artifacts.",
            "counter_sources":{"physical":"PFL_LAUNCH bytes=input read, result_bytes=payload, outputs, checked, cycles; PFL_RETURN pio_words=32-bit reads, write_bytes=DMA writes, b_responses, write_fault. Each tile counted once.",
                "time":"PFL_LAUNCH + PFL_RETURN by first token. return_ns is driver result/counter readback. device_ns includes DMA writes. out_copy_ns is kernel copy to user. Adjacent scopes are subtracted; each publish_ns counted once per role. The measured parts do not exhaust application wall time.",
                "inclusive_and_cpu_ns":"Parent envelopes and input preparation thread CPU time overlap nonoverlap_wall_ns. Never add these. Each prompt/arm column is the median of six request totals."}}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs",type=Path)
    path=p.parse_args().runs
    try:
        raw=path.read_bytes()
        report=analyze([json.loads(line) for line in raw.splitlines()])
        report["raw_sha256"]=hashlib.sha256(raw).hexdigest()
        print(json.dumps(report,indent=2,allow_nan=False))
    except (KeyError,OSError,TypeError,ValueError,ArithmeticError) as e:
        p.exit(1,f"Gen1 cohort rejected: {e}\n")


if __name__=="__main__":
    main()
