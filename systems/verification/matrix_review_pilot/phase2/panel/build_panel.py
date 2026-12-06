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


# Each fault is one localized behavioral edit to its specified good parent.
# Parent 0 is pristine. Parent 1 or 2 references the corresponding control.
CONTROLS = {
    "storage_filter": [
        ("Order the signed lane operands before unsigned magnitude subtraction",
         "delta[8] ? -delta[7:0] : delta[7:0]",
         "(query < value) ? value - query : query - value"),
        ("Use explicit arrival and retirement events for the elastic slot",
         """end else if (in_ready) begin
            pending <= in_valid && distance <= in_threshold;
            if (in_valid) begin""",
         """end else begin
            if (out_valid && out_ready)
                pending <= 1'b0;
            if (in_valid && in_ready) begin
                pending <= distance <= in_threshold;"""),
    ],
    "gemm_tile": [
        ("Factor first-beat selection into the accumulator feedback input",
         """reg signed [31:0] accum;

                always @(posedge clk) begin
                    if (in_valid && in_ready)
                        accum <= (first_beat ? 32'sd0 : accum) + extended_product;""",
         """reg signed [31:0] accum;
                wire signed [31:0] previous = first_beat ? 32'sd0 : accum;

                always @(posedge clk) begin
                    if (in_valid && in_ready)
                        accum <= previous + extended_product;"""),
        ("Reset the row selector explicitly on the final transferred row",
         "row_index <= row_index + 2'd1;",
         "row_index <= out_last ? 2'd0 : row_index + 2'd1;"),
    ],
}
STORAGE = [
    (0, "qualification", "SF-2", "Comparator drops one bit of threshold precision",
     "distance <= in_threshold;", "distance[10:1] <= in_threshold[10:1];", "adjacent"),
    (1, "arithmetic", "SF-1/SF-2", "Order comparison treats signed lane inputs as unsigned",
     "(query < value) ?", "($unsigned(query) < $unsigned(value)) ?", "cross_sign"),
    (2, "elastic_control", "SF-2/SF-3", "Early discard accepts a miss into an occupied stalled slot",
     "(!pending || out_ready)", "(!pending || out_ready || distance > in_threshold)", "reject_held"),
    (0, "elastic_control", "SF-1/SF-2", "An idle bus qualifies and inserts its stale payload",
     "pending <= in_valid && distance <= in_threshold;", "pending <= distance <= in_threshold;", "idle_bus"),
    (2, "reset", "SF-4", "Pop-ready bypass escapes the reset qualifier",
     "!reset && (!pending || out_ready)", "(!reset && !pending) || (pending && out_ready)", "reset_pop"),
    (0, "qualification", "SF-2/SF-3", "Retiring a repeated record ID suppresses its replacement",
     "in_valid && distance <= in_threshold;",
     "in_valid && distance <= in_threshold && !(pending && out_id == in_id);", "repeat_id"),
]
GEMM = [
    (0, "arithmetic", "GEMM-2", "Broadcast sign wire for B is taken from the top column",
     "wire signed [7:0] b = in_b[8*col +: 8];",
     "wire signed [8:0] b = {in_b[31], in_b[8*col +: 8]};", "sign_broadcast"),
    (1, "arithmetic", "GEMM-2", "MAC performs signed saturation on accumulator overflow",
     "accum <= previous + extended_product;", """begin : saturating_add
                            reg signed [32:0] sum;
                            sum = previous + extended_product;
                            accum <= sum[32] == sum[31] ? sum[31:0] :
                                     (sum[32] ? 32'h80000000 : 32'h7fffffff);
                        end""", "signed_overflow"),
    (1, "tile_state", "GEMM-2", "All-zero A write gating preserves the preceding tile's result",
     "if (in_valid && in_ready)\n                        accum",
     "if (in_valid && in_ready && (|in_a))\n                        accum", "zero_tile"),
    (2, "tile_state", "GEMM-1/GEMM-2", "An idle source's last indication closes the tile early",
     "end else if (in_valid && in_ready) begin", "end else if (in_ready) begin", "idle_last"),
    (2, "handshake", "GEMM-3", "Lookahead ready accepts the next tile during the final drain",
     "!reset && !draining;", "!reset && (!draining || (out_last && out_ready));", "next_tile"),
    (0, "lane_mapping", "GEMM-2", "Output mux discards the high bit of its row selector",
     "out_data = rows[row_index];", "out_data = rows[row_index[0]];", "upper_row"),
]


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
    "adjacent": """offer(0,9,1,8); #1;
        if(out_valid!==0) $fatal(1,"witness: score above the threshold emitted");""",
    "cross_sign": "offer(64'hfe,1,2,2047); want(2,3);",
    "reject_held": """offer(0,3,6,9); out_ready=0; want(6,3);
        in_valid=1; in_query=0; in_vector=7; in_threshold=2; in_id=7;
        tick; want(6,3);""",
    "idle_bus": """offer(0,1,8,8); want(8,1); in_valid=0; in_vector=0; tick; #1;
        if(out_valid!==0) $fatal(1,"witness: phantom result on empty input");""",
    "reset_pop": """offer(0,1,9,9); in_valid=1; out_ready=1; reset=1; #1;
        if(in_ready!==0 || out_valid!==0) $fatal(1,"witness: unmasked reset handshake");""",
    "repeat_id": "offer(0,1,21,4); want(21,1); offer(0,2,21,4); want(21,2);",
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
    "sign_broadcast": "beat(2,32'h000000ff,1); want(128'h00000000_00000000_00000000_fffffffe,0);",
    "signed_overflow": "repeat(131071) beat(32'h80,32'h80,0); beat(32'h80,32'h80,1); want(128'h80000000,0);",
    "zero_tile": "beat(3,4,1); want(128'd12,0); repeat(4) tick; beat(0,7,1); want(0,0);",
    "idle_last": """beat(3,4,0); in_valid=0; in_last=1; tick; #1;
        if(out_valid!==0) $fatal(1,"witness: invalid last closed tile");
        beat(2,5,1); want(128'd22,0);""",
    "next_tile": """beat(1,2,1); repeat(3) tick;
        in_valid=1; in_last=1; in_a=3; in_b=5; #1;
        if(out_valid!==1 || out_last!==1 || in_ready!==0)
            $fatal(1,"witness: simultaneous tile boundary handshakes");""",
    "upper_row": "beat(32'h00030001,4,1); want(128'd4,0); tick; want(0,0); tick; want(128'd12,0);",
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
        parents = [reference] + [apply_once(reference, before, after)
                                  for _, before, after in CONTROLS[design]]
        rows = [(family, requirement, description, apply_once(parents[parent], before, after), witness, parent)
                for parent, family, requirement, description, before, after, witness in defects]
        rows += [("canonical", None, "Unchanged reference RTL", reference, None, 0)]
        rows += [("equivalent", None, description, parents[i], None, 0)
                 for i, (description, _, _) in enumerate(CONTROLS[design], start=1)]
        for family, requirement, description, source, witness, parent in rows:
            identifier = hashlib.sha256(("panel2|" + design + "|" + description).encode()).hexdigest()[:12]
            rtl = out / "samples" / identifier / f"{design}.v"
            rtl.parent.mkdir(parents=True)
            rtl.write_text(source)
            cases.append({"id": identifier, "design": design, "rtl": str(rtl.relative_to(out)), "sha256": digest(rtl),
                          "faulty": bool(witness), "family": family, "requirements": requirement,
                          "parent_sha256": hashlib.sha256(parents[parent].encode()).hexdigest(),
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
