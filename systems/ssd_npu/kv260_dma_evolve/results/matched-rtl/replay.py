"""Recompute matched RTL deltas from the published receipts."""
from pathlib import Path
import hashlib
import json

HERE = Path(__file__).resolve().parent
pair = json.loads((HERE / "pair.json").read_bytes())
traffic = json.loads((HERE / "pair-traffic.json").read_bytes())["runs"]
runs = pair["runs"]
for name, counters in traffic.items():
    run = runs["serial" if name == "scalar" else name]
    assert counters["full_csv_sha256"] == run["trace_sha256"]
    ports = [p for phase in counters["phases"].values() for p in phase["ports"]]
    copies = counters["public_copy_events_outside_descriptors"]
    assert sum(p["r"]*16 for p in ports) == run["read_bytes"]
    assert sum(p["ar"] for p in ports) == run["physical_AR"]
    assert sum(p["b"] for p in ports) + sum(p["b"] for p in copies) == run["physical_B"]
    assert sum(p["wbytes"] for p in ports) + 16*sum(p["w"] for p in copies) == run["write_bytes_including_derived_copy_payload"]
s, p = runs["serial"], runs["pair"]
assert pair["native_projection_words"] == 351616 and pair["equal_KV_rows"] == 126
diff = s["cycles"] - p["cycles"]
key = "selected_local_op3_4_5_8_9_12"
active = sum(t["active_clocks"] for t in traffic["scalar"]["phases"].values()) - sum(t["active_clocks"] for t in traffic["pair"]["phases"].values())
print(f"Short2 full decoder: {diff:,} clocks saved, {100*(s['cycles']/p['cycles']-1):.3f}% device throughput gain; {active-diff:,} extra clocks outside descriptors.")
print(f"Position 1 selected local ops: {p[key]['clocks_at_positions_0_1'][1]-s[key]['clocks_at_positions_0_1'][1]:,} extra clocks; {p[key]['ar_at_positions_0_1'][1]-s[key]['ar_at_positions_0_1'][1]:,} extra HP0 read transactions.")
receipt = HERE / "n4-no-stalls.jsonl"
assert hashlib.sha256(receipt.read_bytes()).hexdigest() == "936a781625ba45f114b9fc1cfe2b58bc449bbeab0b4852935bb9ae889c839b5d"
rows = [json.loads(line) for line in receipt.read_text().splitlines()]
for prompt, pos in [("short",0),("storage",6)]:
    group = [r for r in rows if r["prompt"]==prompt and r["position"]==pos]
    native, filtered = sorted(group,key=lambda r:r["plain"],reverse=True)
    for r in group:
        assert (r["rows"],r["MHz"],r["GBps"],r["stalls"],r["fault"],r["fallback"]) == (262144,125,12,0,0,0)
    for field in ("score_bits","winner","activation_sha256"):
        assert native[field] == filtered[field]
    assert native["engine"] == "native" and filtered["engine"] == "filtered"
    print(f"N4H1 {prompt}/{pos}: {native['cycles']:,} -> {filtered['cycles']:,} clocks, {100*(1-filtered['cycles']/native['cycles']):.3f}% fewer; ID {native['winner']}, score 0x{native['score_bits']:08x}.")

rms = HERE / "rms"
def parsed(log):
    return {s.split()[0]: dict(t.split("=") for t in s.split()[1:])
            for s in (rms / log).read_text().splitlines()}

old, new = parsed("base.log"), parsed("candidate.log")
score = json.loads((rms / "score.json").read_text())
savings = {}
for label in ("normal-k", "normal-attn", "normal-embedding"):
    a, b = old[label], new[label]
    assert all(a[k] == b[k] for k in ("exact","hash","ar","r","aw","w","b","width"))
    n = int(a["width"])
    assert int(b["exact"]) == n
    savings[str(n)] = int(a["cycles"]) - int(b["cycles"])
    assert savings[str(n)] == 12*(n//4 - 1)
saved = sum(cnt*savings[n] for label in ("full","storage")
            for n,cnt in score[label]["commands_by_width"].items())
total = sum(score[z]["request_cycles"] for z in ("full","storage"))
assert saved == score["joint"]["projected_saved_cycles"] == 13207680
print(f"RMSNorm: {saved:,} of {total:,} clocks projected saved, {100*(total/(total-saved)-1):.3f}% projected fixed-clock throughput.")
