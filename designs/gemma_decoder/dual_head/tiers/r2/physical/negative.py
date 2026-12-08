"""Offline launch-decision and evidence controls; none may start a physical build."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch

import controller as c
from check_run import closed


def rejects(name, fn):
    try:
        fn()
    except (ValueError, subprocess.CalledProcessError, FileExistsError, SystemExit):
        print("REJECT", name)
        return
    raise ValueError("accepted " + name)


def main():
    assert c.has_vivado("S guest task\nS vivado\nZ bootgen") and c.has_vivado("Sl parallel_synth_")
    assert not c.has_vivado("Z vivado\nSs init\nR ps")
    rejects("unobservable guest", lambda: c.has_vivado(""))
    args = {"verdict": "BUILD_FAILED"}
    rejects("failed scalar verdict", lambda: c.check_verdict(args, None, None, None))
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        base = tmp / c.P["predecessor"]
        base.mkdir()
        receipt, paths = base / "review.json", base / "paths.json"
        source = dict(physical_commit=c.P["predecessor_physical"], rtl_commit=c.P["scalar_rtl"], archive_sha256=c.P["predecessor_archive_sha"])
        r = dict(scope="verified-physical-run", source=source, controller_sha256={}, payload={})
        receipt.write_text(json.dumps(r))
        paths.write_text("synthetic control")
        job = "FINISH synthetic rc=0\nPACKAGED-UNQUALIFIED " + str(base / "out/package") + "\n"
        (base / "job.log").write_text(job)
        with patch.dict(c.P, predecessor_paths_sha=c.digest(paths)):
            doc = dict(verdict="PASSED_PRODUCTION_INSPECTION", run=str(base), pid=88161, release_commit=c.P["inspector_commit"],
                       source_archive_sha256=c.P["predecessor_archive_sha"], paths_sha256=c.P["predecessor_paths_sha"],
                       review=str(receipt), review_sha256=c.digest(receipt), source=source, controller_sha256={}, payload={})
            def check(): c.check_verdict(doc, base, receipt, paths)
            check()
            for key in ("run", "source_archive_sha256", "release_commit", "review_sha256"):
                with patch.dict(doc, {key: "swapped"}):
                    rejects("stale scalar " + key, check)
            (base / "job.log").write_text(job.replace("rc=0", "rc=2"))
            rejects("scalar rc=2", check)
            (base / "job.log").write_text(job)
            r["scope"] = "fixture-only"
            receipt.write_text(json.dumps(r))
            with patch.dict(doc, review_sha256=c.digest(receipt)):
                rejects("fixture-only scalar", check)
        ooc = tmp / "resident-head-ooc-r25/release.json"
        ooc.parent.mkdir()
        ooc.write_text('{"measured_periods":[]}')
        with patch.object(c, "RUN", base), patch.object(c, "PHYSICAL", tmp), patch.dict(c.P, ooc_receipt_sha=c.digest(ooc)):
            c.reserved()
            (base / "HOLD").touch()
            rejects("owner hold", c.reserved)
            (base / "HOLD").unlink()
            ooc.write_text('{"measured_periods":[5]}')
            rejects("new OOC disposition", c.reserved)
        with patch.object(c, "RUN", base):
            rejects("consumed one-shot directory", c.main)
        archive = tmp / "source.tar"
        archive.write_bytes(gzip.decompress((c.HERE.parent / "results/tier1-200.tar.gz").read_bytes()))
        stage = tmp / "stage"
        with tarfile.open(archive) as tar:
            tar.extractall(stage, filter="data")
        ports = (stage / "board-ports.txt").read_text().splitlines()
        def wrapper(rows):
            lines = []
            for row in rows:
                name, io, width = row.split()
                bits = "" if width == "1" else f"[{int(width)-1}:0] "
                lines.append(f"{io} {bits}{name};")
            path = tmp / "wrapper.v"
            path.write_text("module gemma_resident_wrapper();\n" + "\n".join(lines) + "\nendmodule\n")
            subprocess.run(["tclsh", stage / "ports.tcl", path, stage / "board-ports.txt"],
                           check=True, capture_output=True)
        wrapper(ports)
        rejects("169-port scalar wrapper", lambda: wrapper([x for x in ports if not x.startswith(("head_clk ", "head_resetn "))]))
        rejects("wrong width in actual wrapper", lambda: wrapper([x.replace("hp0_arqos input 4", "hp0_arqos input 3") for x in ports]))
        def wrong_archive():
            subprocess.run([sys.executable, "-B", c.HERE.parent / "check_archive.py", "tier1-200",
                            c.HERE.parent / "results/tier2-200.tar.gz"], check=True, capture_output=True)
        rejects("different tier archive", wrong_archive)
    markers = ["THREADS general.maxThreads 1", "THREADS synth.maxThreads 1",
               "PS_ONLY 171 generated BD port declarations verified",
               "HEAD_BD post-validation CSR and all four HP clock, reset and AXI connections checked",
               "HEAD_CDC constraints applied on 367 bundled data bits, 80 Gray bits, four control toggles and ten FIFO payloads",
               "HEAD_CDC routed connectivity and active exception precedence checked for 447 crossing bits and four toggles",
               "HEAD_RESET checked 1 downstream decoder endpoints with six STA queries", "CLOCK /csr 125000000 Hz"]
    markers += [f"CLOSED {s} {t} 0.010 ns" for s in ("head", "decoder", "global") for t in ("min", "max")]
    for n in range(4):
        markers += [f"CLOCK /hp{n} 200000000 Hz", f"CLOCK /ps/S_AXI_HP{n}_FPD 200000000 Hz"]
    markers += [f"INFO synthesized successful readmem {rom}.hex" for rom in ("deck", "gelu_groups", "gelu_shapes")]
    log = "\n".join(markers)
    assert len(closed(log)) == 6
    for src, dst in (("447 crossing", "446 crossing"), ("head min 0.010", "head min 0.000"),
                     ("ps/S_AXI_HP3_FPD 200000000", "ps/S_AXI_HP3_FPD 125000000")):
        rejects(dst, lambda: closed(log.replace(src, dst)))
    print("PASS offline controls only")


if __name__ == "__main__":
    main()
