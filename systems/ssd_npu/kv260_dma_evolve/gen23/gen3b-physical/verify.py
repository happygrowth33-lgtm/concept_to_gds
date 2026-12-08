"""Replay the published Gen3b request, timing and qualification evidence."""
import hashlib
import json
import math
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
SSD = HERE.parents[2]


def load(path):
    return json.loads(path.read_bytes())


def main():
    manifest = load(HERE / "physical.json")
    summary = load(HERE / "summary.json")
    inputs = {"ollama.json": SSD / "gemma_board/evidence/ollama.json",
              "holdout.json": SSD / "kv260_max_campaign/evidence/replay/holdout.json"}
    for name, path in inputs.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest["oracle_sha256"][name]
    golden = dict(load(inputs["ollama.json"])["prompts"], holdout=load(inputs["holdout.json"]))
    rows = [json.loads(line) for line in (HERE / "requests.jsonl").read_text().splitlines()]
    assert len(rows) == len({r["label"] for r in rows}) == 20
    assert [r["label"] for r in rows] == manifest["request_schedule"]
    assert all(r["status"] == "ok" and r["qkv_layers"] == 0 for r in rows)
    noisy = []
    for r in rows:
        g = golden[r["prompt"]]["response"]
        assert [2] + g["context"] == r["prompt_ids"] + r["output_ids"]
        assert len(r["prompt_ids"]) == g["prompt_eval_count"] and len(r["output_ids"]) == g["eval_count"] == 16
        assert bytes.fromhex(r["delivered_hex"]).decode() == g["response"] and not r["eog"]
        assert 0 < r["prefill_s"] <= r["ttft_s"] < r["elapsed_s"]
        assert r["threads"] == 3 and r["pool"] == dict(mode="pinned", poll=0, cpus=[0, 1, 2], members=3, checked=3)
        sample = r["cpu_sample"]
        total = sum(sample["busy_fraction"][f"cpu{i}"] for i in range(3))
        assert math.isclose(sample["busy_cores_0_2"], total)
        assert sample["quiet"] == (total <= 0.15 and all(sample["busy_fraction"][f"cpu{i}"] <= 0.15 for i in range(3)))
        if not sample["quiet"]:
            noisy.append(r["label"])
        assert [(h["phase"], h["certified"]) for h in r["head_hooks"]] == [("warmup", 1), ("prefill", 1), ("decode", 15)]
        assert all(h["calls"] == h["certified"] and h["fallback"] == h["errors"] == 0 for h in r["head_hooks"])
        n = len(r["prompt_ids"])
        assert r["counts"]["PFL"]["tiles"] == 17 * math.ceil(n / 8)
        assert r["counts"]["PFL"]["signed_outputs"] == 17 * n * 4096
        assert all(v == 0 for v in r["counts"]["QKV"].values())
        dma = r["dma_returns"]
        assert dma["write_fault"] == dma["pio_words"] == 0
        assert dma["write_bytes"] == 17*n*4096*8 and dma["b_responses"] > 0
    assert noisy == ["1-storage-q0-neon"]
    assert sum(r["qualify"] for r in rows) == 6
    assert sum(r["round"] > 0 for r in rows) == 12
    for qualification in (True, False):
        assert sum(r["prompt"] == "holdout" and r["qualify"] == qualification for r in rows) == 2
    assert sum(r["counts"]["PFL"]["tiles"] for r in rows) == 884
    assert sum(r["counts"]["PFL"]["signed_outputs"] for r in rows) == 24_231_936
    assert sum(r["dma_returns"]["write_bytes"] for r in rows) == 193_855_488
    for arm, result in summary["arms"].items():
        rounds = []
        for n in (1, 2, 3):
            pair = [r for r in rows if r["arm"] == arm and r["round"] == n]
            assert sorted(r["prompt"] for r in pair) == ["short", "storage"]
            rounds.append(dict(round=n, delivered_tokens_per_s=32/sum(r["elapsed_s"] for r in pair),
                               decode_tokens_per_s=30/sum(r["elapsed_s"]-r["ttft_s"] for r in pair),
                               ttft_s={r["prompt"]: r["ttft_s"] for r in pair},
                               quiet=all(r["cpu_sample"]["quiet"] for r in pair)))
        assert rounds == result["rounds"]
        for field in ("delivered_tokens_per_s", "decode_tokens_per_s"):
            assert result["median_"+field] == median(r[field] for r in rounds)
    assert summary["paired"]["cohort"] == manifest["cohort"] == "diagnostic_contended"
    assert not summary["paired"]["all_groups_quiet"] and manifest["qualified_pair"] is None
    assert manifest["attested_by_invocation_journal"] and manifest["starter_image_restored"]
    assert manifest["workload_exit"] == manifest["restoration_exit"] == 0
    print("PASS 20 requests, 320 tokens, byte oracles, worker and DMA counters, four holdouts, round rates and contention")


if __name__ == "__main__":
    main()
