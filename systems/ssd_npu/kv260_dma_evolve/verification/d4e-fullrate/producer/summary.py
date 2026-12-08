"""Tabulate results/<variant>/*.json into summary.json and print the tables used in README.md."""
import json, glob, collections
V = ("orig", "tier1", "q8p2", "full")
t = {}; wit = collections.defaultdict(set); traffic = collections.defaultdict(set)
for f in sorted(glob.glob("results/*/*.json")):
    v = f.split("/")[1]; r = json.load(open(f))
    wit[(r["rows"], r["scope"])].add(r["witness_sha256"])
    for op, o in r["ops"].items():
        t[(v, r["clock"], r["rate_GBps"], op)] = o["elapsed_ps"]
        traffic[(r["rows"], op)].add(tuple((p["ar"], p["r"], p["aw"], p["w"], p["b"]) for p in o["ports"]))
out = {"witness_sha256_by_workload": {f"{k[0]}-{k[1]}": sorted(v) for k, v in wit.items()},
       "per_port_handshake_counts_equal_across_variants_clocks_rates": {f"{k[0]}-{k[1]}": len(v) == 1 for k, v in traffic.items()}, "elapsed_ps": {}, "break_even": {}}
for (v, c, r, op), ps in sorted(t.items()): out["elapsed_ps"][f"{op}|{c}|{r}|{v}"] = ps
P = {"dual166": 6000, "dual182": 5500, "dual200": 5000, "dual222": 4500, "dual250": 4000}
def period_for(v, op, rate, target):
    """Head period at which variant v takes 'target' ps, by linear interpolation between measured clock points."""
    pts = sorted((P[c], t[(v, c, rate, op)]) for c in P if (v, c, rate, op) in t)
    for (p0, e0), (p1, e1) in zip(pts, pts[1:]):
        if min(e0, e1) <= target <= max(e0, e1) and e0 != e1: return p0 + (target - e0) * (p1 - p0) / (e1 - e0)
    return None
for op in ("lm4096", "op16-blk.0.attn_q.weight", "L10-decode-0"):
    for base in ("dual166", "dual200"):
        target = t[("orig", base, 12, op)]; p = period_for("q8p2", op, 12, target)
        out["break_even"][f"{op}|12|q8p2 matches orig at {base}"] = None if p is None else {"period_ps": round(p, 1), "MHz": round(1e6 / p, 2), "extra_frequency_pct": round((P[base] / p - 1) * 100, 2)}
# per decode position, from the measured single-command differences (see README for the assumptions)
est = {}
for c in ("dual166", "dual200"):
    for r in (12, 9, 6):
        d = {op: t[("tier1", c, r, op)] - t[("orig", c, r, op)] for op in ("lm4096", "op16-blk.0.attn_q.weight", "L10-decode-0")}
        e = {op: t[("full", c, r, op)] - t[("tier1", c, r, op)] for op in d}
        est[f"{c}|{r}"] = {"tier1_minus_orig_ps": d, "full_minus_tier1_ps": e,
                           "tier1_per_decode_position_ps": 18 * d["L10-decode-0"] + 72 * d["op16-blk.0.attn_q.weight"],
                           "tier1_head_run_extra_ps": d["lm4096"]}
out["tier1_estimate"] = est
json.dump(out, open("summary.json", "w"), indent=1)
print(out["witness_sha256_by_workload"], out["per_port_handshake_counts_equal_across_variants_clocks_rates"])
for op in ("lm4096", "op16-blk.0.attn_q.weight", "L10-decode-0"):
    print(op)
    for r in (12, 9, 6):
        for c in ("dual166", "dual200"):
            row = [t.get((v, c, r, op)) for v in V]
            print(f"  {r:2d} {c}: " + " ".join(f"{x/1e6:9.3f}" for x in row) + "  " + " ".join(f"{100*(x/row[0]-1):+6.2f}%" for x in row[1:]))
print(json.dumps(out["break_even"], indent=0)); print(json.dumps({k: (v["tier1_per_decode_position_ps"], v["tier1_minus_orig_ps"]) for k, v in est.items()}))
for v in ("orig", "q8p2"):
    for r in (12, 6):
        k = (v, "dual200", r, "lm262144"); print(k, t.get(k))
