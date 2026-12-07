#!/usr/bin/env python3
"""Stage and map gemma_decoder_kv260 (or gemma_attention_endpoint) with the exact Yosys xcup flow."""
import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

MANIFEST_OBJ = "32b3c76db9a4e6a30a51edea36fcd52756061517:experiments/kv260-full-runtime/manifest.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def breakdown(stat: dict, top: str) -> list[dict]:
    """Inclusive primitive counts of every module definition and its instance count below top."""
    modules = stat["modules"]
    names = {n.lstrip("\\"): n for n in modules}
    done: dict[str, dict[str, int]] = {}

    def total(name: str) -> dict[str, int]:
        if name not in done:
            sums = {
                "lut": 0, "ff": 0, "dsp": 0,
                "bram36": 0, "bram18": 0, "ram32m16": 0,
                "carry4": 0, "muxf7": 0, "muxf8": 0, "muxf9": 0,
            }
            for kind, count in modules[name].get("num_cells_by_type", {}).items():
                child = names.get(kind.lstrip("\\"))
                if child:
                    for k, v in total(child).items():
                        sums[k] += count * v
                elif kind[:3] == "LUT" and kind[3:].isdigit():
                    sums["lut"] += count
                elif kind.startswith("FD"):
                    sums["ff"] += count
                elif kind == "DSP48E2":
                    sums["dsp"] += count
                elif kind == "RAMB36E2":
                    sums["bram36"] += count
                elif kind == "RAMB18E2":
                    sums["bram18"] += count
                elif kind == "RAM32M16":
                    sums["ram32m16"] += count
                elif kind == "CARRY4":
                    sums["carry4"] += count
                elif kind == "MUXF7":
                    sums["muxf7"] += count
                elif kind == "MUXF8":
                    sums["muxf8"] += count
                elif kind == "MUXF9":
                    sums["muxf9"] += count
            done[name] = sums
        return done[name]

    instances: dict[str, int] = {}

    def walk(name: str, times: int) -> None:
        instances[name] = instances.get(name, 0) + times
        for kind, count in modules[name].get("num_cells_by_type", {}).items():
            child = names.get(kind.lstrip("\\"))
            if child:
                walk(child, times * count)

    walk(names[top], 1)
    rows = [
        {
            "module": n.lstrip("\\"),
            "instances": k,
            "each": total(n),
            "all_instances_lut": k * total(n)["lut"],
        }
        for n, k in instances.items()
    ]
    return sorted(rows, key=lambda r: -r["all_instances_lut"])


def stage_release(worktree: Path, stage_dir: Path) -> dict:
    stage_dir.mkdir(parents=True, exist_ok=False)
    for sub in ("rtl", "include", "memory"):
        (stage_dir / sub).mkdir()

    manifest_bytes = subprocess.check_output(["git", "cat-file", "blob", MANIFEST_OBJ], cwd=worktree)
    manifest_path = stage_dir / "tensor-manifest.json"
    manifest_path.write_bytes(manifest_bytes)

    prep_dir = stage_dir / "prepared"
    subprocess.run(
        [sys.executable, str(worktree / "designs/gemma_decoder/prepare_system.py"),
         str(manifest_path), str(prep_dir)],
        check=True,
    )
    gate_out = subprocess.check_output(
        [sys.executable, str(worktree / "designs/gemma_decoder/tb/ffn4/ffn_source_gate.py"),
         str(prep_dir), str(manifest_path)],
        text=True,
    )
    (stage_dir / "ffn-source-gate.json").write_text(gate_out)

    receipt = json.loads((prep_dir / "source-manifest.json").read_text())
    for idx, src in enumerate(receipt["compile_files"]):
        p = Path(src)
        shutil.copyfile(p, stage_dir / "rtl" / f"{idx:03d}_{p.name}")

    includes: dict[str, str] = {}
    for src in receipt["hashes"]:
        p = Path(src)
        if p.suffix not in (".vi", ".vh", ".svh"):
            continue
        digest = sha256(p)
        if p.name in includes and includes[p.name] != digest:
            raise ValueError(f"Ambiguous include {p.name}")
        includes[p.name] = digest
        shutil.copyfile(p, stage_dir / "include" / p.name)

    for name in ("deck.hex", "gelu_groups.hex", "gelu_shapes.hex"):
        shutil.copyfile(prep_dir / name, stage_dir / "memory" / name)
    return json.loads(gate_out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--top", default="gemma_decoder_kv260")
    parser.add_argument("--define", action="append", default=[])
    parser.add_argument("--max-mib", type=int, default=2560)
    args = parser.parse_args()

    worktree = Path(__file__).resolve().parents[2]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    stage = out / "stage"
    gate = stage_release(worktree, stage)

    files = sorted(p for p in (stage / "rtl").iterdir() if p.name != "gemma_resident_top.v")

    def q(path: Path) -> str:
        return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'

    defs = ["GQA_FOLDED_EXP", "GQA_OUTPUT_LOOKAHEAD"] + [d for d in args.define if d]
    def_flags = " ".join(f"-D{d}" for d in defs)
    script = f"read_verilog -defer -sv {def_flags} -I../include " + " ".join(q(p) for p in files)
    script += f"\nhierarchy -check -top {args.top}\n"
    script += f"synth_xilinx -family xcup -noiopad -top {args.top}\ncheck\n"
    script += f"tee -o {q(out / 'mapped.json')} stat -json -top {args.top}\n"
    (out / "full.ys").write_text(script)

    peak = 0
    t0 = time.monotonic()
    with (out / "yosys.log").open("w") as log:
        proc = subprocess.Popen(
            ["yosys", "-Q", "-s", str(out / "full.ys")],
            cwd=stage / "memory",
            start_new_session=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        code = proc.wait()

    wall = round(time.monotonic() - t0, 2)
    report: dict = {
        "status": "mapped" if code == 0 else "tool-failure",
        "rc": code,
        "top": args.top,
        "defines": defs,
        "wall_seconds": wall,
        "ffn_source_gate": gate,
        "scope": "all real decoder RTL, PS and SmartConnect excluded" if args.top == "gemma_decoder_kv260" else args.top,
    }
    if code == 0:
        stat = json.loads((out / "mapped.json").read_text())
        cells = stat["design"]["num_cells_by_type"]
        rows = breakdown(stat, args.top)
        lut = sum(cells.get(f"LUT{i}", 0) for i in range(1, 7))
        if rows[0]["each"]["lut"] != lut:
            raise ValueError("Hierarchy totals differ")
        (out / "breakdown.json").write_text(json.dumps(rows, indent=2) + "\n")
        ff = sum(v for k, v in cells.items() if k.startswith("FD"))
        report.update(
            raw_lut1_6=lut,
            flipflops=ff,
            block_ram36=cells.get("RAMB36E2", 0),
            block_ram18=cells.get("RAMB18E2", 0),
            uram=cells.get("URAM288", 0) + cells.get("URAM288_BASE", 0),
            dsp=cells.get("DSP48E2", 0),
            ram32m16=cells.get("RAM32M16", 0),
            ram64m8=cells.get("RAM64M8", 0),
            carry4=cells.get("CARRY4", 0),
            muxf7=cells.get("MUXF7", 0),
            muxf8=cells.get("MUXF8", 0),
            muxf9=cells.get("MUXF9", 0),
            minimum_slices_from_lut_ff=max((lut + 7) // 8, (ff + 15) // 16),
        )
    (out / "resource.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2), flush=True)
    raise SystemExit(code if code >= 0 else 1)


if __name__ == "__main__":
    main()
