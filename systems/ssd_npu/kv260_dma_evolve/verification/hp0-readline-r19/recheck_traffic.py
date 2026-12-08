"""Restore and audit the four R19 numeric trace sidecars without private payloads."""
import argparse
import csv
import gzip
import json
from pathlib import Path
from shutil import copyfileobj
import sys
from tempfile import TemporaryDirectory
from subprocess import check_output

from matrix import CASES, FIXTURE, HERE, require, sha

sys.path.insert(0, str(HERE / "stimulus/scorer"))
sys.path.insert(0, str(HERE / "stimulus/comparison"))
from ddr_score import check_local_decode, check_stats
from compare import compare, replay


def restore_and_check(case, out):
    archived = HERE / "matrix" / case
    score = json.loads((archived / "score.json").read_text())
    require(sha(archived / "full.csv") == score["hashes"]["full.csv"], "full.csv hash")
    out.mkdir()
    (out / "full.csv").write_bytes((archived / "full.csv").read_bytes())
    for name in ("axi.csv", "logical.csv", "decode-local.csv"):
        pin = score["hashes"][name]
        with gzip.open(HERE / "traces" / (pin + ".csv.gz"), "rb") as src:
            with (out / name).open("wb") as dst:
                copyfileobj(src, dst)
        require(sha(out / name) == pin, case + " decompressed SHA-256 " + name)
    with (out / "full.csv").open() as source:
        commands = {(int(row[1]), int(row[2])): tuple(map(int, row[3:]))
                    for row in csv.reader(source) if row[0] == "retire"}
    latency = tuple(map(int, case.split("-")[1:]))
    require(tuple(score["requested_first_r_and_b_cycles"]) == latency, "latency profile")
    stats, logical = check_stats(out, *latency, commands)
    require(stats == score["per_engine_port"], "channel accounting " + case)
    actual = check_local_decode(out, logical)
    require(actual == score["decode_local_trace"], "decode address accounting " + case)


def check_all(root):
    for case in CASES:
        restore_and_check(case, root / case)
    with (HERE / "stimulus/arena-ranges.tsv").open() as f:
        rows = list(csv.reader(f, delimiter="\t"))
    require([r[0] for r in rows[1:6]] == ["coeff", "head", "scratch", "cache", "rope"], "range order")
    arenas = [(int(base), int(base) + int(size)) for _, base, size in rows[1:6]]
    # Preserve the schema the second oracle expects. Its fourth column is unused.
    fixture = root / "fixture"
    fixture.mkdir()
    (fixture / "arenas.tsv").write_text("".join("\t".join(r + ["-"]) + "\n" for r in rows))
    (fixture / "expected.tsv").write_bytes((FIXTURE / "expected.tsv").read_bytes())
    for profile in ("1-1", "24-12"):
        baseline, candidate = (root / (design + "-" + profile) for design in ("m4", "readline"))
        base_demands, base_model = replay(baseline, arenas, baseline=True)
        candidate_demands, model = replay(candidate, arenas, baseline=False)
        require(base_demands == candidate_demands and base_model == model, "ordered decode logical demands")
        result = {"decode_model": model, "matched": compare(baseline, candidate)}
        recorded = json.loads((HERE / "matrix" / ("comparison-" + profile + ".json")).read_text())
        require(json.loads(json.dumps(result)) == recorded, "full address-model and retirement comparison " + profile)
        del base_demands, candidate_demands
        predicted = check_output([sys.executable, "-B", HERE / "stimulus/address-model/ddr_lines.py",
                                  baseline / "decode-local.csv", candidate / "decode-local.csv",
                                  fixture / "arenas.tsv"])
        reference = HERE / "matrix" / ("address-predictions-" + profile + ".json")
        require(predicted == reference.read_bytes(), "second demand-only address predictor " + profile)
    print("PASS all per-command AXI handshakes, exact decode demand and physical address order, and byte hashes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", type=Path, help="retain the original CSVs in a new output directory")
    args = parser.parse_args()
    if args.extract:
        args.extract.mkdir()
        check_all(args.extract)
    else:
        with TemporaryDirectory() as tmp:
            check_all(Path(tmp))
