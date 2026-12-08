"""Run the pinned v2 formal proof, producer traffic or paired Yosys measurement in isolation."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
OUTPUT = Path(sys.argv[2]).resolve()
OUTPUT.mkdir(parents=True, exist_ok=True)

def run(args, cwd):
    return subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, check=True).stdout

def store(name, data):
    (OUTPUT / (name + ".json")).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")

def version(binary, flag):
    return run([binary, flag], ROOT).splitlines()[0]

def simulate(v):
    rows = []
    for revision, rtl, flags in [(2, "gemma_write_coalescer2.v", []), (1, "v1_wrap.v", ["-DV1"])]:
        run(["iverilog", "-g2012", *flags, "-s", "tb", "-o", "sim", "tb.sv", rtl], v)
        for mode in range(5):
            for seed in (range(1,4) if revision == 2 else [1]):
                output = run(["vvp", "-n", "sim", f"+mode={mode}", f"+seed={seed}"], v)
                assert output.count("RESULT ") == 1
                r = {k:int(n) for k,n in re.findall(r"(\w+)=(\d+)", output.split("RESULT ")[1])}
                stalled = revision == 1 and mode in (1,4)
                assert bool(r["stuck"]) == stalled and bool(r["byte_mismatch_or_frame"]) == stalled
                assert (r["mode"],r["seed"]) == (mode,seed)
                if not stalled:
                    assert r["writes"] == r["beats"] and r["page_cross"] == 0 and r["max_burst"] == 16
                    assert r["bresp_errors"] == (revision == 2) and r["sticky_error"] == 0
                producer = (v/"evidence/sim.txt").read_text().splitlines()
                assert any(x.startswith(f"v{revision} ") and "RESULT "+output.split("RESULT ")[1].splitlines()[0].strip() in x for x in producer)
                rows.append({"revision": revision, **r})
    store("simulation", {"tool":version("iverilog","-V"), "runs":rows})

def formal(v):
    args = ["/usr/bin/python3", shutil.which("sby")]
    run([*args, "-f", "coalescer2.sby", "prove"], v)
    job = v/"coalescer2_prove"
    assert (job/"status").read_text().split()[0] == "PASS"
    for f in ["logfile_basecase.txt","logfile_induction.txt"]:
        data = (job/"engine_0"/f).read_text()
        assert "Status: passed" in data
        (OUTPUT/f).write_text(data)
    assert "Temporal induction successful." in (OUTPUT/"logfile_induction.txt").read_text()
    store("proof", {"status":"PASS", "solver":version("z3","--version"), "yosys":version("yosys","-V"),
                    "sby":run([*args,"--version"],v).strip(),"depth":4,
                    "resolved_job_sha256":hashlib.sha256((job/"config.sby").read_bytes()).hexdigest()})

def area(v):
    rows = {}
    for name, f in [("v1",v.parent/"write-coalescer/gemma_write_coalescer.v"),("v2",v/"gemma_write_coalescer2.v")]:
        top=f.stem
        script=f"read_verilog {f.relative_to(v.parent)}\nsynth_xilinx -family xcup -top {top}\ntee -o {name}.json stat -json\n"
        (v.parent/f"{name}.ys").write_text(script)
        run(["yosys","-Q","-T","-s",f"{name}.ys"],v.parent)
        j=json.loads((v.parent/f"{name}.json").read_text()); cells=j["modules"]["\\"+top]["num_cells_by_type"]
        if name == "v2":
            published=json.loads((v/"evidence/yosys.json").read_text())
            assert cells == published["modules"]["\\"+top]["num_cells_by_type"]
        rows[name]={"cells":cells,"LUT1_to_6":sum(cells.get("LUT"+str(n),0) for n in range(1,7)),
                    "script":script,"rtl_sha256":hashlib.sha256(f.read_bytes()).hexdigest()}
    store("area",{"tool":version("yosys","-V"),"results":rows})

def directed(v):
    receipt = {}
    bench = v/"independent_tb.sv"
    shutil.copyfile(ROOT/bench.name, bench)
    cases = {"original":v/"gemma_write_coalescer2.v"}
    cases.update({f.parent.name:f for f in sorted((v/"mut").glob("*/gemma_write_coalescer2.v"))})
    assert len(cases)==9
    for case, rtl in cases.items():
        run(["iverilog","-g2012","-s","independent_tb","-o","sim",bench.name,str(rtl.relative_to(v))], v)
        r=subprocess.run(["vvp","sim"],cwd=v,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        lines=r.stdout.splitlines()
        if case == "original":
            assert r.returncode==0 and sum(l.startswith("PASS ") for l in lines)==3
        else:
            assert r.returncode!=0 and any(l.startswith("FATAL:") for l in lines), case
        receipt[case]={"rtl_sha256":hashlib.sha256(rtl.read_bytes()).hexdigest(),"exit":r.returncode,
                       "observations":[l for l in lines if l.startswith(("PASS ","FATAL:"))]}
    store("directed",{"tool":version("iverilog","-V"),"cases":receipt})

def b_failure(v):
    # Depth four is insufficient for a reset-to-failed-B stimulus.
    f = v/"gemma_write_coalescer2.v"
    shutil.copyfile(v/"mut/bresp_ignored"/f.name,f)
    job = (v/"coalescer2.sby").read_text()
    options=job.replace("prove: mode prove","prove: mode bmc").replace("prove: depth 4","prove: depth 8")
    (v/"b_failure.sby").write_text(options)
    r=subprocess.run(["/usr/bin/python3",shutil.which("sby"),"-f","b_failure.sby","prove"],cwd=v,
                     stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    assert r.returncode==2
    log=(v/"b_failure_prove/engine_0/logfile.txt").read_text()
    assert "coalescer2_props.vh:88." in log and "Status: failed" in log
    (OUTPUT/"bresp_ignored_bmc8.txt").write_text(log)
    shutil.copyfile(v/"b_failure_prove/engine_0/trace.vcd",OUTPUT/"bresp_ignored_step6.vcd")
    store("bresp-negative",{"original_prove_depth4":"UNKNOWN","new_bmc_depth8":"FAIL","exit":r.returncode,
                            "solver":version("z3","--version"),"mutant_sha256":hashlib.sha256(f.read_bytes()).hexdigest(),
                            "sby":options})

with tempfile.TemporaryDirectory() as tmp:
    s = Path(tmp)/"source"
    shutil.copytree(ROOT/"source", s)
    {"simulate":simulate,"formal":formal,"area":area,"directed":directed,"b_failure":b_failure}[sys.argv[1]](s/"write-coalescer-v2")
