"""Re-run the public R19 directed transport, decoder range and mutation tests."""
import argparse
import json
from pathlib import Path
from shutil import copy, which
from subprocess import run
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
TESTS = HERE / "validation/readline"


def recheck(root, formal):
    tests = root / "designs/gemma_decoder/tb/readline"
    tests.mkdir(parents=True)
    for name in ("mutations.py", "ranges_tb.sv", "transport_tb.sv", "transport_formal.sv", "transport.sby"):
        copy(TESTS / name, tests / name)
    sources = {}
    for test, design, name in (
        ("unit", "gemma_tensor_move", "gemma_tensor_axi.sv"),
        ("ranges", "gemma_decoder", "gemma_decoder.v"),
    ):
        src = root / "designs" / design / "rtl" / name
        src.parent.mkdir(parents=True)
        copy(HERE / "candidate" / name, src)
        sources[test] = src
    rom = HERE / "validation/rom"
    for test, top in (("unit", "transport_tb"), ("ranges", "ranges_tb")):
        binary = root / (test + ".vvp")
        run(["iverilog", "-g2012", "-I", rom, "-s", top, "-o", binary,
             sources[test], tests / (top + ".sv")], check=True, capture_output=True)
        log = run(["vvp", binary], cwd=rom, check=True, capture_output=True, text=True).stdout
        recorded = (HERE / "validation" / (test + ".log")).read_text().splitlines()
        if log.splitlines()[0] != recorded[0]:
            raise ValueError(test + " result differs from its recorded transcript")
        print(recorded[0])
    out = root / "mutations"
    run(["python3", tests / "mutations.py", out, rom], capture_output=True, check=True)
    results = (out / "receipt.json").read_text().replace(str(root) + "/", "")
    recorded = (HERE / "validation/mutation-receipt.json").read_text()
    if json.loads(results) != json.loads(recorded):
        raise ValueError("mutation failures differ from their recorded witnesses")
    print("PASS all seven mutations produced their recorded RTL failures")
    if formal:
        for job in ("bmc", "coherence", "cover"):
            target = root / job
            run(["sby", "-d", target, "transport.sby", job], check=True, cwd=tests)
            if (target / "status").read_text().split()[0] != "PASS":
                raise ValueError(job + " formal check failed")
            if job == "cover" and "step 22" not in (target / "logfile.txt").read_text():
                raise ValueError("fill followed by a hit was not reached at the recorded step")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formal", action="store_true", help="also run the three sby tasks")
    args = parser.parse_args()
    if any(which(tool) is None for tool in ("iverilog", "vvp")):
        raise SystemExit("Install Icarus Verilog and its vvp runtime")
    with TemporaryDirectory() as d:
        recheck(Path(d).resolve(), args.formal)
