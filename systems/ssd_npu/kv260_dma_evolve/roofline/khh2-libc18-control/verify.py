"""Check exact requests, independent noise arithmetic, same-image pairing and holdouts."""
import hashlib
import json
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
SSD = HERE.parents[2]


def read(path):
    return json.loads(path.read_bytes())


def check_noise(row):
    b = row["noise"]
    if not b["bounded"]:
        assert row["shadow"] and not row["quiet"] and row["competing_core_upper"] is None
        return
    assert b["sample_count"] >= 2 and b["stable_trial"] and b["fixed_clocks"] and b["sensor_coverage"]
    assert not b["apt_lock_seen"] and b["clock_disagreement_s"] <= 0.02
    assert 0 <= b["start_pad_s"] <= .55 and 0 <= b["end_pad_s"] <= .55 and 0 < b["max_gap_s"] <= .55
    hz = b["clock_ticks_hz"]
    competing_s = (b["busy_ticks"] - b["client_ticks"]) / hz
    uncertainty_s = 10 / hz + 4 * b["endpoint_acquisition_time_s"]
    assert competing_s >= -uncertainty_s
    upper = (max(0, competing_s) + uncertainty_s) / row["wall_s"]
    assert upper == row["competing_core_upper"] and row["quiet"] == (upper <= .15)


def main():
    facts = read(HERE / "control.json")
    runs = [json.loads(x) for x in (HERE / "requests.jsonl").read_text().splitlines()]
    files = {"ollama.json": SSD / "gemma_board/evidence/ollama.json",
             "holdout.json": SSD / "kv260_max_campaign/evidence/replay/holdout.json"}
    for name, path in files.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == facts["input_sha256"][name]
    oracle = dict(read(files["ollama.json"])["prompts"], holdout=read(files["holdout.json"]))
    order = [(n,p,a) for n in (1,2,3) for i,p in enumerate(("short","storage"))
             for a in (("head","cpu") if (n+i)%2 else ("cpu","head"))]
    assert [(r["round"],r["prompt"],r["arm"]) for r in runs] == order + [(0,"holdout","head"),(0,"holdout","cpu"),(-1,"short","head")]
    for r in runs:
        g = oracle[r["prompt"]]["response"]
        assert r["prompt_ids"] == [2]+g["context"][:-16] and r["output_ids"] == g["context"][-16:]
        assert len(r["prompt_ids"]) == g["prompt_eval_count"] and g["eval_count"] == len(r["output_ids"]) == 16
        assert not r["eog"] and bytes.fromhex(r["delivered_hex"]).decode() == g["response"]
        assert 0 < r["prefill_s"] <= r["ttft_s"] < r["elapsed_s"] < r["wall_s"]
        assert r["threads"] == r["batch_threads"] == 3 and r["worker_cpus"] == [0,1,2] and r["poll"] == 0
        check_noise(r)
        if r["arm"] == "cpu":
            assert not r["head_dma"] and not r["head_hooks"] and not r["head_decision_ids"]
            continue
        assert r["head_decision_ids"] == r["output_ids"]
        for (phase,n),d,h in zip((("warmup",1),("prefill",1),("decode",15)),r["head_dma"],r["head_hooks"],strict=True):
            assert d["phase"] == h["phase"] == phase and d["calls"] == h["calls"] == h["certified"] == n
            assert h["checked"] == (n if r["shadow"] else 0) and h["errors"] == h["fallback"] == d["flagged_calls"] == 0
            assert d["cycles"] > 0 and d["ports"] == len(d["lanes"]) == 4
            assert d["rows"] == n*262144 and d["bytes"] == n*178260672
            for lane in d["lanes"]:
                assert lane == dict(bytes=n*44565168,rows=n*65536,beats=n*2785323,flags_or=0,flagged_calls=0)
    assert [r["round"] for r in runs if r["shadow"]] == [-1]
    scored = [r for r in runs if not r["shadow"]]
    assert len(scored) == 14 and all(r["quiet"] for r in scored)
    checked = {}
    for arm in ("cpu","head"):
        rounds = []
        for n in (1,2,3):
            rs = [r for r in runs if r["arm"] == arm and r["round"] == n]
            rounds.append(dict(rate=32/sum(r["elapsed_s"] for r in rs),
                               tail=30/sum(r["elapsed_s"]-r["ttft_s"] for r in rs),
                               ttft={r["prompt"]:r["ttft_s"] for r in rs},prefill={r["prompt"]:r["prefill_s"] for r in rs}))
        checked[arm] = dict(rounds=rounds, median=median(r["rate"] for r in rounds),tail_median=median(r["tail"] for r in rounds))
        hold, = [r for r in runs if r["round"] == 0 and r["arm"] == arm]
        assert facts["holdout"][arm] == dict(delivered_tps=16/hold["elapsed_s"],after_first_tps=15/(hold["elapsed_s"]-hold["ttft_s"]),ttft_s=hold["ttft_s"])
    gain = [y["rate"]/x["rate"]-1 for x,y in zip(checked["cpu"]["rounds"],checked["head"]["rounds"])]
    assert facts["stats"] == dict(records=15,arms=checked,paired_gains=gain,median_paired=median(gain))
    assert facts["qualification"] == "measured" and facts["original_restored"] and facts["workload_exit"] == 0
    assert facts["same_boot_as_gen3b"] and facts["fixture_passed"] == [True, True]
    assert all(d["quiescent"] == 1 and d["pending"] == 0 and d["pl0_ref_hz"] == 99999999 for d in facts["quiescence"].values())
    print("PASS 15 exact requests, 14 quiet scored, 4-port counts, pooled search medians, CPU control, holdouts and closure")


if __name__ == "__main__":
    main()
