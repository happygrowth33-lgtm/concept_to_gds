"""Offline checks only. Run with Python 3 and dtc/fdtget installed."""
import os
from pathlib import Path
import subprocess
import tempfile

here = Path(__file__).resolve().parent
source = (here / "deploy_body4.sh").read_text()
app = "kv260-head4-body4-prefill"
design = here.parents[1] / "hw4prefill/designs/kv260_live_prefill/fpga/bench.dts"
spec = design.read_text().replace("APPNAME", app)
part = source[source.index("check_dtbo()"):source.index("live_afi()")]
expected = {"matched": (None, None), "width": ("<9 0>", "<9 1>"),
            "fifth": ("0xa0300000", "0xa0380000"), "clock": ("&zynqmp_clk 71", "&zynqmp_clk 72"),
            "clock_provider": ("&zynqmp_clk 71", "&wrong_clk 71"),
            "worker_name": ('"worker3"', '"worker4"'), "head": ("0xa0020000", "0xa0030000")}
with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    for name, (old, new) in expected.items():
        text = spec if old is None else spec.replace(old, new)
        assert old is None or text != spec
        subprocess.run(["dtc", "-q", "-@", "-I", "dts", "-O", "dtb", "-o",
                       str(root / (app + ".dtbo")), "-"], input=text.encode(), check=True)
        run = subprocess.run(["bash", "-c", part + '\ncheck_dtbo'], env=dict(os.environ, private=td, app=app))
        assert (run.returncode == 0) == (old is None), name
print(f"PASS exact DTBO and {len(expected)-1} rejected revisions")

# Exercise only the extracted rollback body. No sysfs calls or real xmutil commands.
rollback = source[source.index("rollback_body()"):source.index("restore() {")]
with tempfile.TemporaryDirectory() as td:
    stub = r"""
stage(){ :; }
stop(){ exit "$1"; }
devices=(/nonexistent/head /nonexistent/body /nonexistent/fifth)
modules=(khh2 prj4 pfl1)
revoke_grants(){ echo revoke >>"$record"; [[ $fault != revoke ]]; }
read_fw(){ cat "$record.fw"; }
await_image(){ [[ $(read_fw) == "${1:+$1.bit.bin}" ]]; }
ensure_driver(){ echo "ensure $1" >>"$record"; [[ $fault != "missing$1" ]]; }
all_idle(){ echo check-all >>"$record"; [[ $fault != busy ]]; }
rmmod(){ echo "rmmod $1" >>"$record"; [[ $fault != "unload$1" ]]; }
xmutil(){
  echo "xmutil $*" >>"$record"
  if [[ $1 == unloadapp ]]; then : >"$record.fw"; else echo "$2.bit.bin" >"$record.fw"; fi
}
"""
    for fault in ("none", "revoke", "missing1", "busy", "unloadprj4"):
        rec = Path(td)/"order"
        rec.write_text("")
        Path(str(rec)+".fw").write_text(app+".bit.bin")
        script = stub + rollback + '\nrollback_body 42'
        run = subprocess.run(["bash","-c",script], env=dict(os.environ, app=app,
                             starter="starter", record=str(rec), fault=fault))
        events = rec.read_text().splitlines()
        if fault == "none":
            assert run.returncode == 42 and events == ["revoke","ensure 0","ensure 1","ensure 2",
                    "check-all","rmmod pfl1","rmmod prj4","rmmod khh2","xmutil unloadapp 0",
                    "xmutil loadapp starter"], events
        else:
            assert run.returncode != 42 and not any(x.startswith("xmutil ") for x in events), events
            if fault != "unloadprj4":
                assert not any(x.startswith("rmmod ") for x in events)
print("PASS rollback order and four independent stop paths")
