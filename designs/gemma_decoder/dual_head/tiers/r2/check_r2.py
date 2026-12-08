"""Check four R2 stages against actual scalar declarations, dual-clock integration and negative controls."""
import argparse
import gzip
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from stage_r2 import HERE, OLD_SUMS, WRAPPER, build, digest
from verify_stage import verify
from hierarchy import head_instances, FLAGS
from replay import clock_profile

TB=HERE.parents[1]/"tb"


def run(cmd,cwd=None,reject=None):
    p=subprocess.run(cmd,cwd=cwd,capture_output=True,text=True)
    text=p.stdout+p.stderr
    if reject is not None:
        if not p.returncode or reject not in text:
            raise ValueError(f"Expected rejection {reject}: {text[-1000:]}")
    elif p.returncode:
        raise RuntimeError(f"{cmd[0]} failed: {text[-1500:]}")
    return text


def scalar_oracle(path):
    if digest(path)!=WRAPPER:
        raise ValueError("Wrong actual Vivado R2 scalar wrapper")
    text=re.sub(r"/\*.*?\*/|//[^\n]*","",path.read_text(),flags=re.S)
    m=re.search(r"\bmodule gemma_resident_wrapper\s*\((.*?)\);",text,re.S)
    names=[n.strip() for n in m[1].split(",")]
    decls=re.findall(r"^\s*(input|output|inout)\s*(?:\[(\d+):0\])?\s*(\w+)\s*;",text,re.M)
    ports={n:[io,int(msb)+1 if msb else 1] for io,msb,n in decls}
    if len(names)!=169 or len(set(names))!=169 or len(decls)!=169 or set(names)!=set(ports):
        raise ValueError("Unexpected generated scalar declaration list")
    return ports


def instrument(ports):
    # None of these fixture port declarations are generated from the staged board-ports.json.
    decl=",\n".join(f"{io} wire [{width-1}:0] {name}" for name,(io,width) in ports.items())
    assigns="\n".join(f"assign {name}=r2_probe.{sig};" for name,sig in
                 (("decoder_clk","sc"),("decoder_resetn","sr"),("head_clk","hc"),("head_resetn","hr")))
    return f"module gemma_resident_wrapper(\n{decl});\n{assigns}\nendmodule\n"


def probe():
    root="gemma_resident_top.decoder"
    lines=[]
    def eq(expr,target):
        lines.append(f'if ({expr} !== {target}) $fatal(1,"connection {expr}");')
    for i in range(4):
        for ch in ["ar","aw"]:
            for sig,val in (("lock","1'b0"),("qos","4'b0"),("prot","3'b010")):
                eq(f"gemma_resident_top.fabric.hp{i}_{ch}{sig}",val)
    for path in (root,root+".reset_fence"):
        for port,ref in (("clk","sc"),("head_clk","hc"),("resetn","sr"),("head_resetn","hr")):
            eq(f"{path}.{port}",ref)
    for p in (root+".head",*(f"{root}.dual_hp[{i}].fabric" for i in range(4))):
        for port,ref in (("clk","sc"),("head_clk","hc"),("resetn","srun"),("head_resetn","hrun")):
            eq(p+"."+port,ref)
    for port,ref in (("sys_clk","sc"),("head_clk","hc"),("sys_resetn","srun"),("head_resetn","hrun")):
        eq(root+".head.bridge."+port,ref)
    for i in (0,2):
        for chan in ("ar","aw","w","r","b"):
            p=f"{root}.dual_hp[{i}].fabric.crossing.{chan}_fifo"
            fwd=chan in ("ar","aw","w")
            for sig,ref in (("s_clk","sc" if fwd else "hc"),("m_clk","hc" if fwd else "sc"),
                            ("s_resetn","srun" if fwd else "hrun"),("m_resetn","hrun" if fwd else "srun")):
                eq(p+"."+sig,ref)
    checks="\n".join(lines)
    return f"""\x60timescale 1ns/1ps
module r2_probe;
reg sc=0,hc=0,sr=0,hr=0;
wire srun={root}.sys_run,hrun={root}.head_run;
task check; begin {checks} end endtask
task pulse_s; begin #1;sc=1;#1;check();sc=0;#1;check();end endtask
task pulse_h; begin #1;hc=1;#1;check();hc=0;#1;check();end endtask
task release_domains; begin
    sr=1;hr=1;#1;check();
    repeat(2) pulse_s();if(srun!==0 || hrun!==0)$fatal(1,"early release");
    pulse_s();if(srun!==1 || hrun!==0)$fatal(1,"sys release");
    repeat(2) pulse_h();if(hrun!==0)$fatal(1,"early head");
    pulse_h();if(hrun!==1)$fatal(1,"head release");
end endtask
initial begin
    #1;check();repeat(3) begin pulse_s();pulse_h();end
    release_domains();
    hr=0;#1;check();if(srun!==0 || hrun!==0)$fatal(1,"head reset fence");
    repeat(3) begin pulse_s();pulse_h();end
    release_domains();
    sr=0;#1;check();if(srun!==0 || hrun!==0)$fatal(1,"sys reset fence");
    $display("PASS 24 HP sidebands, raw clocks/resets, 4 HP domains, 10 directional channel FIFOs, reset assertion and 3-edge release");$finish;
end endmodule
"""


def compile_probe(stage,work,oracle,mutate=None,error=None):
    work.mkdir()
    stub=work/"dual_interface_fixture.v"
    stub.write_text(instrument(oracle))
    (work/"probe.sv").write_text(probe())
    src=sorted((stage/"rtl").glob("*"))
    if mutate:
        file,old,new=mutate
        original=stage/"rtl"/file
        text=original.read_text()
        if text.count(old)!=1:
            raise ValueError("Mutation anchor missing: "+old)
        m=work/file
        m.write_text(text.replace(old,new))
        src[src.index(original)]=m
    for p in (stage/"memory").iterdir():
        shutil.copyfile(p,work/p.name)
    outfile=work/"top.vvp"
    log=run(["iverilog","-g2012","-s","gemma_resident_top","-s","r2_probe","-I",stage/"include",
             *["-D"+f for f in FLAGS],"-o",outfile,*src,stub,work/"probe.sv"],cwd=work)
    (work/"elaboration.log").write_text(log)
    if len(src)!=69:
        raise ValueError("Wrong production HDL inventory")
    result=run(["vvp",outfile],cwd=work,reject=error)
    if error is None:
        if "PASS 24 HP sidebands" not in result:
            raise ValueError(result)
        return len(head_instances(outfile))


def validate_graph(stage):
    bd={"valid":None,"same_leaf":"same BD net","hp_ps":"same BD net","hp_reset":"same BD net",
        "csr_clk":"same BD net","hp_iface":"Incorrect AXI link","csrbundle":"Wrong ASSOCIATED_BUSIF","split_reset":"same BD net"}
    xdc={"valid":None,"legitimate_mode":None,"missing":"Wrong width","wrong_driver":"Unexpected producer",
         "wrong_domain":"Wrong-domain decoder reset","wrong_clear":"Wrong reset clear fanin",
         "raw_bypass":"Raw reset bypass","relaxed_min":"Wrong ordinary decoder reset min requirement",
         "shadowed":"Expected 5.0ns","negative_slack":"negative decoder reset","violated_skew":"Missing or violated routed bus-skew"}
    for kind,cases,arg in (("bd",bd,stage),("xdc",xdc,stage/"cdc_constraints.tcl")):
        for case,expected in cases.items():
            run(["tclsh",TB/(kind+"_fixture.tcl"),arg,case],reject=expected)
    return {"BD":list(bd),"CDC_constraints":list(xdc)}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ("r2_tar","observed_scalar","stage_root","new_results"):
        ap.add_argument(arg,type=Path)
    args=ap.parse_args()
    archive,observed,root,out=[p.resolve() for p in vars(args).values()]
    out.mkdir()
    scalar=scalar_oracle(observed)
    dual={**scalar,"head_clk":["output",1],"head_resetn":["output",1]}
    receipt={"observed_scalar_wrapper_sha256":WRAPPER,"real_scalar_ports":len(scalar),"dual_fixture_ports":len(dual),"stages":{}}
    for key in OLD_SUMS:
        tier,freq=key.split("-")
        stage=root/key/"stage"
        verify(stage)
        # Matching old authenticated BD and route Tcl also binds requested clock values.
        period,_=clock_profile(stage)
        if json.loads((stage/"board-ports.json").read_text())!=dual:
            raise ValueError("Dual declarations disagree with observed scalar plus the two new ports")
        # The genuine R2 PS has no head clock/reset outputs.
        run(["tclsh",stage/"ports.tcl",observed,stage/"board-ports.txt"],reject="head_clk expected")
        work=out/key
        work.mkdir()
        oracle_file=work/"oracle.v"
        oracle_file.write_text(instrument(dual))
        dtbo=work/"identity.dtbo"
        run(["dtc","-@","-I","dts","-O","dtb","-o",dtbo,stage/"resident.dts"])
        firmware=json.loads((stage/"source-manifest.json").read_text())["firmware_name"]
        if run(["fdtget","-t","s",dtbo,"/fragment@0/__overlay__","firmware-name"]).strip()!=firmware+".bit.bin":
            raise ValueError("Compiled firmware identity")
        if run(["fdtget","-t","s",dtbo,"/fragment@1/__overlay__/gemma-decoder@a0800000","compatible"]).strip()!="nexus,"+firmware+"-experimental":
            raise ValueError("Compiled driver identity")
        count=run(["tclsh",stage/"ports.tcl",oracle_file,stage/"board-ports.txt"])
        if "171 generated BD port declarations verified" not in count:
            raise ValueError(count)
        # Physical scalar shell elaboration remains a separate witness.
        pins=work/"scalar-ports.txt"
        pins.write_text("".join(f"{n} {io} {w}\n" for n,(io,w) in scalar.items()))
        if "169 generated BD port declarations verified" not in run(["tclsh",stage/"ports.tcl",observed,pins]):
            raise ValueError("Wrong scalar count")
        rebuilt=work/"reproduced"
        build(archive,rebuilt,freq,tier)
        tar=key+".tar"
        if digest(rebuilt/tar)!=digest(root/key/tar) or (rebuilt/"stage/SHA256SUMS").read_bytes()!=(stage/"SHA256SUMS").read_bytes():
            raise ValueError("Reproduction drift")
        transport=work/(tar+".gz")
        with transport.open("wb") as f,gzip.GzipFile(fileobj=f,filename="",mode="wb",compresslevel=9,mtime=0) as z:
            with (rebuilt/tar).open("rb") as source:
                shutil.copyfileobj(source,z)
        scopes=compile_probe(stage,work/"positive",dual)
        graphs=validate_graph(stage)
        receipt["stages"][key]={"archive_sha256":digest(root/key/tar),"manifest_sha256":digest(stage/"SHA256SUMS"),
             "members":len((stage/"SHA256SUMS").read_text().splitlines()),"R40_reference_sha256":OLD_SUMS[key],
             "expected_head_period_ps":period,"production_HDL_files":69,"checked_head_hierarchy_nodes":scopes,
             "compiled_signal_and_double_reset_probe":"pass","compiled_overlay_sha256":digest(dtbo),
             "firmware_basename":firmware,"routed_bitstream_sha256":None,"graph_cases":graphs}
        receipt["stages"][key]["transport_gzip_sha256"]=digest(transport)
    stage=root/"tier1-200/stage"
    controls={}
    wire_file=out/"wrapper-negative.v"
    for tag,name,change in (("missing_head_reset","head_resetn",None),("lock_wrong_direction","hp1_arlock",["output",1]),
                            ("qos_wrong_width","hp3_awqos",["input",3])):
        mutant=dict(dual)
        if change is None:
            del mutant[name]
        else:
            mutant[name]=change
        wire_file.write_text(instrument(mutant))
        run(["tclsh",stage/"ports.tcl",wire_file,stage/"board-ports.txt"],reject=name+" expected")
        run([sys.executable,stage/"verify_wrapper.py",wire_file,stage/"board-ports.json"],reject=name)
        controls[tag]="rejected by real build Tcl and independent Python declaration gates"
    for tag,parts,why in [
        ("secure_prot",("gemma_resident_top.v",".hp2_arprot(3'b010)",".hp2_arprot(3'b000)"),"connection gemma_resident_top.fabric.hp2_arprot"),
        ("missing_qos",("gemma_resident_top.v",".hp3_awqos(4'b0000)",".hp3_awqos()"),"connection gemma_resident_top.fabric.hp3_awqos"),
        ("bad_lock",("gemma_resident_top.v",".hp0_awlock(1'b0)",".hp0_awlock(1'b1)"),"connection gemma_resident_top.fabric.hp0_awlock"),
        ("coupled_head_clock",("gemma_resident_top.v",".clk(clk), .head_clk(head_clk)",".clk(clk), .head_clk(clk)"),"connection gemma_resident_top.decoder.head_clk"),
        ("aliased_head_reset",("gemma_resident_top.v",".clk(clk), .head_clk(head_clk), .head_resetn(head_resetn)",".clk(clk), .head_clk(head_clk), .head_resetn(resetn)"),"connection gemma_resident_top.decoder.head_resetn"),
        ("reversed_R_FIFO_clock",("gemma_hp_lane_cdc.sv","r_fifo(head_clk,head_resetn","r_fifo(clk,head_resetn"),"fabric.crossing.r_fifo.s_clk")]:
        compile_probe(stage,out/("negative-"+tag),dual,parts,why)
        controls[tag]="rejected by linked HDL probe"
    with tempfile.TemporaryDirectory() as temp:
        bad=Path(temp)/"mutant"
        shutil.copytree(stage,bad)
        (bad/"rtl/unlisted.v").write_text("module fake;endmodule\n")
        try:
            verify(bad)
        except ValueError as e:
            if "inventory" not in str(e):raise
        else:raise ValueError("Accepted unlisted HDL")
        controls["unlisted_RTL"]="rejected before elaboration"
    try:
        verify(stage,receipt["stages"]["tier2-200"]["manifest_sha256"])
    except ValueError as e:
        if "independently selected" not in str(e):raise
    else:raise ValueError("Accepted swapped tier")
    controls["swapped_tiers"]="rejected by independent manifest"
    receipt["negative_controls"]=controls
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")


if __name__=="__main__":
    main()
