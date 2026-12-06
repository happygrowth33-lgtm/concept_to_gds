"""Map and simulate an isolated, fully registered balanced signed dot tree."""
import csv
import json
import random
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT / "mapping"
EVIDENCE.mkdir(exist_ok=True)


def run(argv, work):
    return subprocess.run(argv, cwd=work, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, check=True).stdout


def pack(values):
    return "".join(f"{value & 255:02x}" for value in reversed(values))


def vectors(lanes, path):
    rng = random.Random(260 + lanes)
    cases = [([-128]*lanes, [-128]*lanes), ([127]*lanes, [127]*lanes),
             ([-128]*lanes, [127]*lanes), ([0]*lanes, [127]*lanes)]
    for _ in range(100):
        cases.append(([rng.randrange(-128, 128) for _ in range(lanes)],
                      [rng.randrange(-128, 128) for _ in range(lanes)]))
    with path.open("w") as out:
        for a, b in cases:
            reference = sum(x*y for x, y in zip(a, b))
            print(pack(a), pack(b), reference, file=out)


def map_size(lanes, work):
    vectors(lanes, work / "stimulus.txt")
    run(["iverilog", "-g2012", "-s", "capacity_dot_tb",
         f"-Pcapacity_dot_tb.LANES={lanes}", "-o", "sim",
         str(ROOT / "capacity_dot.sv"), str(ROOT / "capacity_dot_tb.sv")], work)
    sim = run(["vvp", "sim", "+vectors=stimulus.txt"], work)
    verdict = sim.splitlines()[0]
    assert verdict.startswith(f"PASS lanes={lanes} vectors=104 ")
    (EVIDENCE / f"sim-{lanes}.txt").write_text(verdict + "\n")
    commands = [f'read_verilog -sv "{ROOT / "capacity_dot.sv"}"',
                f"chparam -set LANES {lanes} capacity_dot",
                "synth_xilinx -family xcup -top capacity_dot -noiopad -noclkbuf",
                "check -assert", "tee -o stats.json stat -json"]
    run(["yosys", "-Qq", "-p", "; ".join(commands)], work)
    raw = (work / "stats.json").read_text()
    (EVIDENCE / f"stat-{lanes}.json").write_text(raw.rstrip() + "\n")
    counts = json.loads(raw)["design"]["num_cells_by_type"]
    return dict(lanes=lanes, latency_edges=lanes.bit_length(), initiation_interval=1,
                dsp=counts.get("DSP48E2", 0),
                lut_primitives=sum(counts.get(f"LUT{i}", 0) for i in range(1, 7)),
                ff=counts.get("FDRE", 0), carry4=counts.get("CARRY4", 0),
                achieved_MHz="unknown")


if __name__ == "__main__":
    (EVIDENCE / "versions.txt").write_text(run(["yosys", "-V"], ROOT) +
                                           run(["iverilog", "-V"], ROOT).splitlines()[0] + "\n")
    rows = []
    for lanes in [16, 32, 64, 128, 256, 512]:
        with tempfile.TemporaryDirectory(dir=EVIDENCE) as work:
            rows.append(map_size(lanes, Path(work)))
    with (ROOT / "mapped-int8.csv").open("w") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
