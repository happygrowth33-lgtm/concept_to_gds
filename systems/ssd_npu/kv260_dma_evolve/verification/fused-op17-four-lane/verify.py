"""Check counters, evidence lineage, declared scratch and standalone dot area."""
import argparse
import hashlib
import json
import runpy
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONTROL = HERE.parent / "fused-op17-prefill"
PIN = "b99c4aa5ede2ba51d46decf0ee41a81c543a0ad0"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_file(path):
    return json.loads(path.read_text())


def verify_source():
    # Resolve the immutable source objects in any checkout that has fetched
    # the experiment branch. No working-tree files are used.
    def check(path, witnesses):
        text = subprocess.check_output(["git", "show", PIN + ":" + path], cwd=HERE, text=True)
        assert all(item in text for item in witnesses), path

    top = "experiments/op17-contexts/op17_pair.sv"
    rtl = "designs/gemma_resident_head/rtl/"
    check(top, ["for(genvar p=0;p<4;p=p+1) begin: ports", "kv_hp_reader reader(", "op17_context_lane lane(",
                "for(genvar h=0;h<2;h=h+1) begin: destinations", "gemma_ffn_pairs pairs(",
                "gemma_body_writer writer(", "assign retired_epoch[h]=base_position+16'(h)+16'd1;"])
    check(rtl + "gemma_ffn_pairs.sv", ["for(p=0;p<4;p=p+1) begin: bank", "reg [31:0] gate[0:511]",
                                        "reg [31:0] up[0:511]", "reg [271:0] hidden[0:63]"])
    check("experiments/op17-contexts/op17_context_lane.sv", ["reg [271:0] activations[0:1][0:63]"])
    check(rtl + "gemma_body_writer.sv", ["parameter integer PORTS=4", "DEPTH=512/PORTS",
                                         "for(p=0;p<PORTS;p=p+1) begin: buffers", "reg [127:0] ram[0:DEPTH-1]"])
    check("designs/kv260_live_prefill/rtl/kv_hp_reader.v", ["FIFO_DEPTH      = 128", "reg [127:0]       data_fifo [0:FIFO_DEPTH-1]"])
    check("experiments/op17-pair/op17_pair.sv", [".cmd_epoch(position+16'(h)+16'd1)"])
    check("experiments/op17-pair/bench.cpp", ["d.retired_epoch[h]==pos+1"])
    check("designs/gemma_decoder/tb/ffn4/ffn_system.cpp", ["dut.cmd_first_key,dut.cmd_visible_keys}"])
    check("designs/gemma_decoder/rtl/gemma_decoder.v", ["assign cmd_epoch = epoch;", "epoch <= begin_epoch;"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", action="store_true")
    args = parser.parse_args()
    if args.source:
        verify_source()
    receipt = json_file(HERE / "receipt.json")
    control = json_file(CONTROL / "receipt.json")
    assert digest(HERE / "receipt.json") == "3ded68cd32b424ff474ea424c03252e21116376f145095d7c88f16ad7d822cae"
    assert digest(CONTROL / "receipt.json") == "1e9caad960f24451964832c05d9abdd243579f54417815503bdddfa2050f1b09"
    assert receipt["binding"] == {k: control["binding"][k] for k in receipt["binding"]}
    renamed = {"geglu_product_fp32_from_a53_table": "geglu_product_fp32_table_model",
               "hidden_q8_blocks": "post_geglu_q8_blocks", "hidden_q8_bytes": "post_geglu_q8_bytes",
               "external_down_fp32": "down_external_fp32"}
    assert {renamed.get(k, k): v for k, v in receipt["each_run_comparisons"].items()} == control["each_run_comparisons"]
    assert {n["file"]: n["result"] for n in receipt["negatives"]} == {n["mutated"]: n["observed"] for n in control["negatives"]}
    raw = runpy.run_path(str(CONTROL / "verify.py"))["decode_log"]
    assert [r["mode"] for r in receipt["runs"]] == [0, 1, 2]
    for r in receipt["runs"]:
        mode = r["mode"]
        assert raw(HERE / "raw" / f"mode{mode}.log") == r
        serial, eight = sorted((c for c in control["runs"] if c["mode"] == mode), key=lambda c: c["pair"])
        assert r["elapsed"] == r["retire0"] - r["issue0"] == [81440, 81654, 90870][mode]
        assert r["elapsed"] - eight["elapsed"] == [7111, 6153, 63][mode]
        assert serial["elapsed"] > r["elapsed"]
        assert r["phases"] == eight["phases"] and len(r["phases"]) == 12
        assert sum(v["r"] * 16 for v in r["phases"]) == 4_177_920
        assert sum((p["r"] - p["activation_r"]) * 16 for p in r["ports"]) == 4_177_920
        assert sum(p["activation_r"] * 16 for p in r["ports"]) == 1376
        assert all(p["peak"] == 8 for p in r["ports"])
        assert r["aw"] == r["b"] == 20 and r["w"] * 16 == 5120
        s0, s1 = r["stages"]
        assert s0["last_visible"] < s0["last_b"] < s0["head_retired"] < s1["first_visible"]
        assert s1["last_visible"] < s1["last_b"] < s1["head_retired"]
        assert s1["head_retired"] + (23 if mode else 0) == r["retire0"]
        assert (r["hp2_blocked_clocks"] > 0) == (mode == 2)
    capacities = [2*2*4*512*4, 2*64*34, 4*2*64*34, 2*4*(512//4)*16, 4*128*16]
    assert capacities == [32768, 4352, 17408, 16384, 8192]
    area = json_file(HERE.parent / "prefill-reuse-r26/four-lane-dot-area.json")["points"]
    assert area["op16_context_dot"]["source_sha256"] == receipt["tagged_dot_sha256"]
    for n, count, expect in [("gemma_q8_exact", 4, (25144, 5936, 168)),
                              ("gemma_q8_exact", 8, (50288, 11872, 336)),
                              ("op16_context_dot", 4, (28176, 7016, 168))]:
        assert tuple(count*area[n][k] for k in ("raw_lut1_6", "ff", "dsp48e2")) == expect
    print("PASS three raw runs, comparison fixtures, traffic, fences, declared scratch and mapped dot subtotals")


if __name__ == "__main__":
    main()
