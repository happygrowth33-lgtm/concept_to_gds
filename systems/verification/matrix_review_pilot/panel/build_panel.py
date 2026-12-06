#!/usr/bin/env python3
"""Rebuild the fixed independent fault corpus and run its directed witnesses."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, contents):
    path.write_text(json.dumps(contents, indent=2) + "\n")


# The snippets below are single localized source edits. Witness code is kept
# separate and checks only public ports at well-defined sample points.
STORAGE = [
    ("arithmetic", "SF-2", "Absolute-value sign taken from the low byte",
     "delta[8] ?", "delta[7] ?", "wide_diff"),
    ("arithmetic", "SF-2", "Upper four-lane partial sum loses its top carry",
     "wire [9:0] half1", "wire [8:0] half1", "upper_carry"),
    ("field_mapping", "SF-2", "Last adder input repeats the neighboring lane",
     "{1'b0, magnitude[6]} + {1'b0, magnitude[7]}",
     "{1'b0, magnitude[6]} + {1'b0, magnitude[6]}", "lane7"),
    ("field_mapping", "SF-1/SF-2", "Captured ID drops its most significant bit",
     "out_id <= in_id;", "out_id <= in_id[14:0];", "id_msb"),
    ("qualification", "SF-2", "Threshold comparison excludes equal scores",
     "distance <= in_threshold;", "distance < in_threshold;", "inclusive"),
    ("elastic_control", "SF-3", "Idle input clears a held pending result",
     "end else if (in_ready) begin", "end else if (in_ready || !in_valid) begin", "hold_idle"),
    ("elastic_control", "SF-2/SF-3", "Output retirement takes priority over simultaneous refill",
     "end else if (in_ready) begin", "end else if (pending && out_ready) begin\n            pending <= 1'b0;\n        end else if (in_ready) begin", "refill"),
    ("elastic_control", "SF-4", "Reset clears a pending result only when the sink is ready",
     "pending <= 1'b0;", "if (out_ready) pending <= 1'b0;", "reset_held"),
]
GEMM = [
    ("arithmetic", "GEMM-2", "Signed product is one bit too narrow for -128 times -128",
     "wire signed [15:0] product = a * b;", "wire signed [14:0] narrow_product = a * b;\n                wire signed [15:0] product = narrow_product;", "signed_min"),
    ("arithmetic", "GEMM-2", "Per-lane accumulator silently truncates to signed 24 bits",
     "reg signed [31:0] accum;", "reg signed [23:0] accum;", "accum_width"),
    ("lane_mapping", "GEMM-1/GEMM-2", "B operand selection uses the output row index",
     "in_b[8*col +: 8]", "in_b[8*row +: 8]", "b_select"),
    ("lane_mapping", "GEMM-2", "Output serializer reverses the four column lanes",
     "rows[row][32*col +: 32]", "rows[row][32*(3-col) +: 32]", "col_order"),
    ("tile_state", "GEMM-2", "Accumulator initialization is armed only by reset",
     "first_beat <= in_last;", "first_beat <= 1'b0;", "two_tiles"),
    ("tile_state", "GEMM-1/GEMM-2", "MAC write ignores input valid on a bubble",
     "if (in_valid && in_ready)\n                        accum", "if (in_ready)\n                        accum", "input_bubble"),
    ("output_control", "GEMM-3", "Output row counter advances during backpressure",
     "else if (out_valid && out_ready) begin", "else if (out_valid) begin", "stall_row"),
    ("output_control", "GEMM-2/GEMM-3", "Final row marker is gated by sink readiness",
     "out_last = out_valid &&", "out_last = out_valid && out_ready &&", "last_stall"),
]
CONTROLS = {
    "storage_filter": [
        ("Two's complement absolute-value spelling",
         "-delta[7:0]", "((~delta[7:0]) + 8'd1)"),
        ("Complementary inclusive comparison",
         "distance <= in_threshold;", "!(distance > in_threshold);"),
    ],
    "gemm_tile": [
        ("Reduction AND detects binary row three",
         "row_index == 2'd3", "(&row_index)"),
        ("Signed assignment extends the 16-bit product to 32 bits",
         "{{16{product[15]}}, product}", "$signed(product)"),
    ],
}
SF_SETUP = """
reg clk=0, reset=0, in_valid=0, out_ready=1;
reg [63:0] in_query=0, in_vector=0;
reg [15:0] in_id=0;
reg [10:0] in_threshold=0;
wire in_ready,out_valid;
wire [15:0] out_id;
wire [10:0] out_distance;
storage_filter dut(.*);
task tick; begin #4; clk=1; #1; clk=0; #1; end endtask
task offer(input [63:0] q, v, input [15:0] id, input [10:0] limit); begin
    in_valid=1; in_query=q; in_vector=v; in_id=id; in_threshold=limit; #1;
    if(in_ready!==1) $fatal(1,"witness: required offer was not accepted");
    tick;
end endtask
task want(input [15:0] id,input [10:0] score); begin
    #1;
    if(out_valid!==1 || out_id!==id || out_distance!==score)
        $fatal(1,"witness: expected id=%h score=%d observed valid=%b id=%h score=%d",
            id,score,out_valid,out_id,out_distance);
end endtask
"""
SF_WITNESSES = {
    "wide_diff": "offer(64'h7f,64'h80,7,2047); want(7,255);",
    "upper_carry": "offer(64'h7f7f7f7f_00000000,64'h80808080_00000000,8,2047); want(8,1020);",
    "lane7": "offer(0,64'h0b000000_00000000,9,2047); want(9,11);",
    "id_msb": "offer(0,0,16'h8001,2047); want(16'h8001,0);",
    "inclusive": "offer(0,7,10,7); want(10,7);",
    "hold_idle": "offer(0,1,11,10); out_ready=0; in_valid=0; want(11,1); tick; want(11,1);",
    "refill": "offer(0,1,12,10); want(12,1); offer(0,2,13,10); want(13,2);",
    "reset_held": """offer(0,3,14,10); out_ready=0; in_valid=0; want(14,3);
        reset=1; tick; reset=0; #1;
        if(out_valid!==0) $fatal(1,"witness: aborted result reappeared");""",
}
GM_SETUP = """
reg clk=0, reset=0, in_valid=0, in_last=0, out_ready=1;
reg [31:0] in_a=0,in_b=0;
wire in_ready,out_valid,out_last;
wire [127:0] out_data;
gemm_tile dut(.*);
task tick; begin #4; clk=1; #1; clk=0; #1; end endtask
task beat(input [31:0] a,b,input last); begin
    in_valid=1; in_last=last; in_a=a; in_b=b; #1;
    if(in_ready!==1) $fatal(1,"witness: input rejected");
    tick; in_valid=0;
end endtask
task want(input [127:0] data,input last); begin
    #1;
    if(out_valid!==1 || out_data!==data || out_last!==last)
        $fatal(1,"witness: expected %h last=%b observed valid=%b data=%h last=%b",
            data,last,out_valid,out_data,out_last);
end endtask
"""
GM_WITNESSES = {
    "signed_min": "beat(32'h80,32'h80,1); want(128'd16384,0);",
    "accum_width": f"repeat(520) beat(127,127,0); beat(127,127,1); want(128'd{521*127*127},0);",
    "b_select": "beat(1,32'h04030201,1); want({32'd4,32'd3,32'd2,32'd1},0);",
    "col_order": "beat(1,3,1); want(128'd3,0);",
    "two_tiles": "beat(2,3,1); want(128'd6,0); repeat(4) tick; beat(4,5,1); want(128'd20,0);",
    "input_bubble": "beat(2,3,0); in_a=5; in_b=7; tick; beat(4,5,1); want(128'd26,0);",
    "stall_row": "beat(32'h0201,1,1); out_ready=0; want(128'd1,0); tick; want(128'd1,0);",
    "last_stall": "beat(32'h02000000,3,1); repeat(3) tick; out_ready=0; want(128'd6,1);",
}


def apply_once(source, before, after):
    if source.count(before) != 1:
        raise RuntimeError(f"Expected a unique edit site for {before!r}")
    return source.replace(before, after)


def run(tool_args):
    return subprocess.run(tool_args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def check(rtl, tb):
    with tempfile.TemporaryDirectory() as sim_dir:
        exe = Path(sim_dir) / "sim"
        compile_result = run(["iverilog", "-g2012", "-s", "witness", "-o", str(exe), str(rtl), str(tb)])
        if compile_result.returncode:
            raise RuntimeError(compile_result.stdout)
        result = run(["vvp", str(exe)])
        if result.returncode == 0 and "WITNESS_PASS" in result.stdout:
            return "pass"
        if result.returncode != 0 and "witness:" in result.stdout:
            return "observable_mismatch"
        raise RuntimeError(f"unexpected vvp exit {result.returncode}: {result.stdout}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="clean checkout at the stated source commit")
    parser.add_argument("--out", type=Path, required=True, help="empty output directory")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise RuntimeError("Output must be an empty directory")
    out.mkdir(parents=True, exist_ok=True)
    cases, proofs, origins = [], [], {}
    for design, defects, setup, witnesses in [
        ("storage_filter", STORAGE, SF_SETUP, SF_WITNESSES),
        ("gemm_tile", GEMM, GM_SETUP, GM_WITNESSES),
    ]:
        source_file = args.source / f"designs/{design}/rtl/{design}.v"
        spec_file = args.source / f"designs/{design}/spec.md"
        origins[design] = {"rtl_sha256": digest(source_file), "spec_sha256": digest(spec_file)}
        reference = source_file.read_text()
        artifacts = out / "witnesses" / design
        artifacts.mkdir(parents=True)
        for name, body in witnesses.items():
            tb = artifacts / f"{name}.sv"
            tb.write_text("module witness;\n" + setup + "\ninitial begin\nreset=1; tick; reset=0; #1;\n" +
                          body + '\n$display("WITNESS_PASS"); $finish;\nend\nendmodule\n')
        rows = [(family, requirement, description, apply_once(reference, before, after), witness)
                for family, requirement, description, before, after, witness in defects]
        rows += [("canonical", None, "Unchanged reference RTL", reference, None)]
        rows += [("equivalent", None, description, apply_once(reference, before, after), None)
                 for description, before, after in CONTROLS[design]]
        for family, requirement, description, source, witness in rows:
            # Fixed order-independent pseudo-identifiers, shared for blind loading.
            identifier = hashlib.sha256((design + "|" + description).encode()).hexdigest()[:12]
            rtl = out / "samples" / identifier / f"{design}.v"
            rtl.parent.mkdir(parents=True)
            rtl.write_text(source)
            cases.append({"id": identifier, "design": design, "rtl": str(rtl.relative_to(out)), "sha256": digest(rtl),
                          "faulty": bool(witness), "family": family, "requirements": requirement,
                          "description": description, "witness": witness})
            for name in ([witness] if witness else witnesses):
                expected = "observable_mismatch" if witness else "pass"
                verdict = check(rtl, artifacts / f"{name}.sv")
                if verdict != expected:
                    raise RuntimeError(f"{design}/{description}/{name}: {verdict} != {expected}")
                proofs.append({"id": identifier, "witness": name, "result": verdict, "compile": "pass"})
    cases.sort(key=lambda row: row["id"])
    write_json(out / "manifest.json", {"version": 1, "source_commit": "2ae0d269d618183275def9bada48aa7e386b6fd6",
                                     "reference_inputs": origins, "cases": cases})
    write_json(out / "blind.json", {"cases": [{k: row[k] for k in ("id", "design", "rtl", "sha256")}
                                               for row in cases]})
    write_json(out / "witness_results.json", proofs)
    shutil.copyfile(Path(__file__), out / "build_panel.py")
    seal = [(str(p.relative_to(out)), digest(p)) for p in sorted(out.rglob("*")) if p.is_file()]
    (out / "SHA256SUMS").write_text("".join(f"{sha}  {name}\n" for name, sha in seal))
    print(f"{len(cases)} cases, {len(proofs)} witness simulations; manifest sha256 {digest(out / 'manifest.json')}")


if __name__ == "__main__":
    main()
