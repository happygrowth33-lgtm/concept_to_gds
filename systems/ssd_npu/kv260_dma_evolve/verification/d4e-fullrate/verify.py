"""Check the four candidate source manifests and recompute all published run comparisons."""
import hashlib
import json
import subprocess
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRODUCER = HERE / "producer"
BASELINE = "8f8311a26e80aabe0f838dc0fb0f4889e81bea3e"
TB = "designs/gemma_decoder/dual_head/tb"
CLOCK = {"dual166": (6000,1177), "dual182": (5500,911), "dual200": (5000,731),
         "dual222": (4500,653), "dual250": (4000,577)}
DROPS = {"gemma_resident_head.sv": ("gemma_resident_head_legal2.sv", "_legal2"),
         "gemma_ffn_bridge.sv": ("gemma_ffn_bridge_p2.sv", "_p2"),
         "pfl_fused_input.v": ("pfl_fused_input_fast_r.v", "_fast_r"),
         "gemma_q8_exact.sv": ("gemma_q8_exact_p2.sv", "_p2")}
CLOCK_OLD = 'CLOCKS={"single":(8000,0),"dual166":(6000,1177),"dual200":(5000,731)}'
CLOCK_NEW = 'CLOCKS={"single":(8000,0),"dual166":(6000,1177),"dual182":(5500,911),"dual200":(5000,731),"dual222":(4500,653),"dual250":(4000,577)}'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def source(rev, name):
    return subprocess.check_output(["git", "-C", HERE, "show", f"{rev}:{name}"])


def verify_sources(directory):
    rev = (directory / "R39-COMMIT").read_text().strip()
    assert rev == (BASELINE if directory.name == "tier1" else "4bedfcbc25bc0ad93f49b4691727254748f48784")
    lines = (directory / "TREE-SHA256").read_text().splitlines()
    assert len(lines) == 86
    for line in lines:
        expected, name = line.split("  ")
        data = source(rev, name)
        base = Path(name).name
        if name == TB + "/absolute_sweep.py":
            assert CLOCK_OLD.encode() in data
            data = data.replace(CLOCK_OLD.encode(), CLOCK_NEW.encode())
        if base in DROPS:
            apply = directory.name == "full" or (
                directory.name == ("q8p2" if base == "gemma_q8_exact.sv" else "tier1"))
            if apply:
                filename, suffix = DROPS[base]
                data = (HERE / "head200-ready" / filename).read_bytes()
                if base == "gemma_ffn_bridge.sv":
                    for symbol in ("gemma_ffn_bridge","gemma_ffn_fp32_bridge"):
                        data = data.replace((symbol + suffix).encode(),symbol.encode())
                else:
                    symbol = Path(base).stem
                    if base != "pfl_fused_input.v":
                        symbol = "module " + symbol
                    data = data.replace((symbol + suffix).encode(), symbol.encode())
        assert sha(data) == expected, (directory.name, name)


witness = json.loads((HERE / "witness-check.json").read_bytes())
timing = {}
traffic = {}
bins = defaultdict(set)
n = defaultdict(int)
gold = json.loads(source(BASELINE, TB + "/absolute_results/results.json"))["profiles"]
for directory in sorted((PRODUCER / "results").iterdir()):
    verify_sources(directory)
    for path in sorted(directory.glob("*.json")):
        r = json.loads(path.read_bytes())
        clock, rate, rows = r["clock"], r["rate_GBps"], r["rows"]
        assert (r["period_ps"], r["phase_ps"]) == CLOCK[clock]
        assert r["witness_sha256"] == witness[str(rows)]["witness_sha256"]
        assert r["onehot_expected_token"] == {4096:3549, 262144:67689}[rows]
        log = path.with_suffix(".log.tail").read_text().splitlines()
        assert log[-1] == "PASS" and set(r["ops"]) == set(witness[str(rows)]["jobs"])
        bins[directory.name, rows].add(r["binary_sha256"])
        n[directory.name, rows] += 1
        for op, row in r["ops"].items():
            elapsed = row["elapsed_ps"]
            assert row["system_cycles"] * 8000 == elapsed
            assert abs(row["head_cycles"] * r["period_ps"] - elapsed) < r["period_ps"]
            assert f"ABS,{op},0,{elapsed},{row['head_cycles']},{row['system_cycles']}" in log
            assert [p["p"] for p in row["ports"]] == list(range(4))
            for p in row["ports"]:
                assert "PORT," + op + "," + ",".join(map(str,p.values())) in log
                assert not p["ar"] or p["first_r_min_ps"] >= 192000
                assert not p["b"] or p["b_min_ps"] >= 96000
            accepted = [[p[k] for k in ("ar","r","aw","w","b")] for p in row["ports"]]
            assert accepted == traffic.setdefault(op,accepted)
            timing[directory.name,clock,rate,op] = elapsed
            if directory.name == "orig":
                for profile in gold:
                    if (profile["clock"],profile["rate_GBps"],profile["op"]) == (clock,rate,op):
                        assert profile["elapsed_ps"] == elapsed
assert all(len(v) == 1 for v in bins.values()) and len(set.union(*bins.values())) == 5
assert dict(n) == {("orig",4096):12,("q8p2",4096):12,("full",4096):12,("tier1",4096):6,("q8p2",262144):2}

def cross(variant, baseline, op):
    points = sorted((period, timing[variant,clock,12,op]) for clock,(period,_) in CLOCK.items())
    goal = timing["orig",baseline,12,op]
    for (p0,t0),(p1,t1) in zip(points,points[1:]):
        if t0 <= goal <= t1 and t0 < t1:
            period = p0 + (goal - t0) * (p1 - p0) / (t1 - t0)
            return round(1e6 / period, 2)
    raise ValueError("No measured bracket")


out = {"matrix_runs":42, "common_four_variant_cells":6, "matched_command_runs":72,
       "break_even_MHz_at_12_GBps":{}, "tier1_conditional_extra_ms":{}, "full_vocab_penalty_ms":{}}
for clock in ("dual166","dual200"):
    out["break_even_MHz_at_12_GBps"][clock] = {
        op: {v: cross(v,clock,op) for v in ("q8p2","full")} for op in witness["4096"]["jobs"]}
    for rate in (6,9,12):
        diff = {op: timing["tier1",clock,rate,op] - timing["orig",clock,rate,op]
                for op in witness["4096"]["jobs"]}
        body = 18 * diff["L10-decode-0"] + 72 * diff["op16-blk.0.attn_q.weight"]
        out["tier1_conditional_extra_ms"][f"{clock}/{rate}"] = {
            "one_decode":(body + diff["lm4096"])/1e9,
            "short":(21*body + 16*diff["lm4096"])/1e9, "storage":(43*body + 16*diff["lm4096"])/1e9}
for rate in (6,12):
    r = json.loads((HERE / "baseline" / f"dual200-262144-{rate}-lm.json").read_bytes())
    assert r["witness_sha256"] == witness["262144"]["witness_sha256"]
    op = r["ops"]["lm262144"]
    assert [[p[k] for k in ("ar","r","aw","w","b")] for p in op["ports"]] == traffic["lm262144"]
    base = next(x for x in gold if (x["op"], x["rate_GBps"], x["clock"]) == ("lm262144", rate, "dual200"))
    assert base["elapsed_ps"] == op["elapsed_ps"]
    out["full_vocab_penalty_ms"][str(rate)] = (timing["q8p2","dual200",rate,"lm262144"]-op["elapsed_ps"])/1e9
print(json.dumps(out, indent=2, sort_keys=True))
