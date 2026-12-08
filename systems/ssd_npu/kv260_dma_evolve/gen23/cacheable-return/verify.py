"""Recompute Gen3b crossover rates from both prompts in every arm and round."""
import hashlib
import json
from pathlib import Path
from statistics import median


def receipt(filename, expected):
    data = (Path(__file__).resolve().parent / filename).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Receipt SHA-256 mismatch for {filename}")
    return json.loads(data)


build_sha = "3747a34fa4c9677224728011cb5fa2fb8f186c2e46ca74a4c426f7a42fe11fe7"
build = receipt("build-evidence.shareable.json", build_sha)
trial = receipt("measured-results.shareable.json",
                "5e43a622847f4149f0e0339abb2a891a2300319d15860816b2e57b23fd89a44b")
assert trial["pretrial_build_receipt_sha256"] == build_sha
for filename, expected in build["candidate"]["generated_source_sha256"].items():
    source = Path(__file__).resolve().parent / "module" / filename
    assert hashlib.sha256(source.read_bytes()).hexdigest() == expected
profile = trial["profile"]
assert profile["common_firmware_sha256"] == build["qualified_firmware"]["image_sha256"]
assert profile["module_sha256"] == {
    "stock": build["stock"]["module_sha256"],
    "cacheable": build["candidate"]["module_sha256"],
}
assert trial["timing_window_counts"] == {"quiet": 12, "total": 12}
assert trial["requests"] == trial["qualifications"] + trial["timed_search"] + trial["untraced_holdouts"] == 36
assert trial["starter_restored_epochs"] == 6 and trial["starter_operating_at_collection"]
assert trial["signed_q40_checked"] == 22_142_976 and trial["dropped_or_failed"] == trial["service_exit"] == 0

metrics = ("delivered_tokens_s", "post_first_tokens_s")
rates = {}
for arm_name, arm in trial["arms"].items():
    rounds = []
    rows = arm["raw_prompt_metrics"]
    assert [row["round"] for row in rows] == [1, 2, 3]
    for row, reported in zip(rows, arm["phase_rates"], strict=True):
        prompts = row["prompt"]
        assert set(prompts) == {"short", "storage"}
        assert reported["round"] == row["round"] and reported["quiet"]
        assert all(p["quiet"] and p["external_busy_cores"] <= 0.15 and
                   p["pre_busy_cores"] <= 0.15 for p in prompts.values())
        elapsed = sum(p["elapsed_s"] for p in prompts.values())
        after_first = sum(p["elapsed_s"] - p["ttft_s"] for p in prompts.values())
        round_rates = {metrics[0]: 32 / elapsed, metrics[1]: 30 / after_first}
        assert all(round_rates[m] == reported[m] for m in metrics)
        rounds.append(round_rates)
    for prompt, summary in arm["prompt_medians"].items():
        for field, value in summary.items():
            assert median(row["prompt"][prompt][field] for row in rows) == value
    assert {m: median(r[m] for r in rounds) for m in metrics} == arm["median_rates"]
    rates[arm_name] = rounds

for metric in metrics:
    changes = [100 * (c[metric] / s[metric] - 1)
               for c, s in zip(rates["cacheable"], rates["stock"], strict=True)]
    assert changes == [r[metric] for r in trial["paired_round_percent"]]
    assert median(changes) == trial["median_paired_percent"][metric]
    print(f"{metric}: {median(changes):+.6f}% median paired change")
