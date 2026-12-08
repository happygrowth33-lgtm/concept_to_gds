"""Rebuild the PC1 lifecycle test using the R19 public captures and Git sources."""
import contextlib
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
R19 = HERE.parent / "hp0-readline-r19"
R25 = HERE.parent / "resident-readline-r25"
sys.path.insert(0, str(HERE / "pc1"))
import replay


def git(*args):
    return subprocess.check_output(["git", "-C", HERE, *args])


def check(tmp):
    score = json.loads((R19 / "matrix/readline-24-12/score.json").read_text())
    frozen = json.loads((R25 / "freeze/source-manifest.json").read_text())
    receipt = json.loads((HERE / "pc1/receipt.json").read_text())
    replay.REPO = tmp / "rtl"
    replay.REPO.mkdir()
    replay.TRACE = tmp / "trace"
    replay.TRACE.mkdir()
    replay.COALESCER = HERE / "standalone/source/write-coalescer-v2/gemma_write_coalescer2.v"
    if hashlib.sha256(replay.COALESCER.read_bytes()).hexdigest() != receipt["coalescer_v2_sha256"]:
        raise ValueError("v2 source pin")
    for name in ("decode-local.csv", "axi.csv"):
        pin = score["hashes"][name]
        with gzip.open(R19 / "traces" / (pin + ".csv.gz"), "rb") as src, (replay.TRACE / name).open("wb") as dst:
            shutil.copyfileobj(src, dst)
    for name in ("full.csv", "system-revision"):
        shutil.copyfile(R19 / "matrix/readline-24-12" / name, replay.TRACE / name)

    # Keep replay.py identical to the measured scorer. Its Git and file comparisons
    # run against verified historical source bytes materialized in this scratch tree.
    for name in receipt["bound_rtl_sha256"]:
        path = replay.REPO / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(git("show", replay.REV + ":" + name))
        if hashlib.sha256(path.read_bytes()).hexdigest() != receipt["bound_rtl_sha256"][name]:
            raise ValueError("RTL file digest " + name)
    deck_compiler = tmp / "compile_program.py"
    deck_compiler.write_bytes(git("show", replay.REV + ":designs/gemma_decoder/compile_program.py"))
    tensor_directory = tmp / "manifest.json"
    tensor_directory.write_bytes(git("show", frozen["model_manifest_object"]))
    if hashlib.sha256(tensor_directory.read_bytes()).hexdigest() != frozen["model_manifest_sha256"]:
        raise ValueError("tensor manifest digest")
    subprocess.run([sys.executable, "-B", deck_compiler, tensor_directory, replay.TRACE / "native",
                    "--context", "2048", "--exact-body", "--exact-head", "--exact-ffn"],
                   check=True, stdout=subprocess.DEVNULL)
    for name, pin in receipt["trace_sha256"].items():
        if hashlib.sha256((replay.TRACE / name).read_bytes()).hexdigest() != pin:
            raise ValueError("reconstructed trace or ROM metadata digest " + name)
    os.environ["GIT_DIR"] = git("rev-parse", "--absolute-git-dir").decode().strip()
    report = io.StringIO()
    with contextlib.redirect_stdout(report):
        replay.main()
    if report.getvalue().encode() != (HERE / "pc1/receipt.json").read_bytes():
        raise ValueError("PC1 replay diverged from the archived receipt")
    print("PASS all five PC1 RTL runs and decode traffic summaries reproduced byte for byte")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Use Python with assertions enabled")
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
