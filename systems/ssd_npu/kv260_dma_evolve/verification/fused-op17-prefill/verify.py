"""Independently compare the cycle and traffic receipts with six raw text logs."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAGES = ("position gate_first gate_last up_first up_last down_first down_last hidden_first "
          "hidden_last first_visible last_visible last_b head_retired").split()
PORTS = ("port ar r activation_r ar_stalls r_stalls first_r last_r "
         "first_weight_r last_weight_r peak").split()
RESULT = ("pair mode elapsed issue0 retire0 issue1 retire1 first_w last_w "
          "aw w b aw_stall w_stall").split()


def decode_log(path):
    found = {"stages": [], "ports": [], "phases": []}
    for line in path.read_text().splitlines():
        tag, *words = line.split()
        values = [int(w) for w in words]
        if tag == "RESULT":
            found.update(zip(RESULT, values, strict=True))
        elif tag == "CONTENTION":
            found["hp2_blocked_clocks"], = values
        else:
            target, fields = {"STAGE": ("stages", STAGES), "HP": ("ports", PORTS),
                              "TRAFFIC": ("phases", ["phase", "port", "ar", "r"])}[tag]
            found[target].append(dict(zip(fields, values, strict=True)))
    return found


def check(run):
    pair, mode = run["pair"], run["mode"]
    cycles = ((147309, 149526, 180183), (74329, 75501, 90807))
    assert run["elapsed"] == cycles[pair][mode] == max(run["retire0"], run["retire1"]) - run["issue0"]
    assert run["w"] == 320 and run["aw"] == run["b"] == 20
    assert [p["port"] for p in run["ports"]] == list(range(4))
    assert all(0 < p["peak"] <= 8 for p in run["ports"])
    assert sum(p["activation_r"] * 16 for p in run["ports"]) == 1376
    assert {(r["phase"], r["port"]) for r in run["phases"]} == {(s, p) for s in range(3) for p in range(4)}
    passes = 1 if pair else 2
    for phase in run["phases"]:
        assert phase["r"] == 21760 * passes == 16 * phase["ar"]
    weights = sum(e["r"] for e in run["phases"]) * 16
    assert weights == 4_177_920 * passes == sum(p["r"] - p["activation_r"] for p in run["ports"]) * 16
    assert run["w"] * 16 == 5120
    assert [s["position"] for s in run["stages"]] == [0, 1]
    for s in run["stages"]:
        assert s["gate_first"] <= s["gate_last"] < s["up_last"] < s["hidden_first"] <= s["hidden_last"]
        assert s["hidden_last"] < s["down_last"] < s["first_visible"] <= s["last_visible"] < s["last_b"]
        assert s["last_b"] < s["head_retired"] <= max(run["retire0"], run["retire1"])
    assert (run["hp2_blocked_clocks"] > 0) == (mode == 2)
    if mode:
        assert run["aw_stall"] > 0 and run["w_stall"] > 0


def main():
    receipt = json.loads((HERE / "receipt.json").read_text())
    assert receipt["native_head_source"] == "692b0fa99a6774530a119c5d3be207e87f4090b2"
    assert receipt["each_run_comparisons"] == {
        "gate_fp32": 4096, "up_fp32": 4096, "geglu_product_fp32_table_model": 4096,
        "post_geglu_q8_blocks": 128, "post_geglu_q8_bytes": 4352,
        "down_trace_fp32": 1280, "down_external_fp32": 1280}
    assert {(n["mutated"], n["exit"]) for n in receipt["negatives"]} == {("hidden1", 1), ("final1", 1)}
    assert len(receipt["runs"]) == 6
    assert {(r["pair"], r["mode"]) for r in receipt["runs"]} == {(p, m) for p in (0, 1) for m in range(3)}
    for r in receipt["runs"]:
        raw = HERE / "raw" / f"pair{r['pair']}-mode{r['mode']}.log"
        assert decode_log(raw) == r
        check(r)
    print("PASS six raw comparisons, stage ordering, byte counts, response fences, two native negatives")


if __name__ == "__main__":
    main()
