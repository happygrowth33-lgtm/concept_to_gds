"""Rerun the producer's original study with inputs from this evidence checkout."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
R19 = HERE.parent / "hp0-readline-r19/matrix"
KHH2 = HERE.parents[1] / "roofline/four-port/result.json"
original = HERE / "study-original"
with tempfile.TemporaryDirectory() as scratch:
    root = Path(scratch)
    study = root / "kv260-max-campaign/full-npu/prefill-reuse-r26"
    artifacts = root / "kv260-gemma-dma-evolve"
    study.mkdir(parents=True)
    for name in ("lane-yosys.json", "study.py"):
        shutil.copyfile(original / name, study / name)
    for profile in ("1-1", "24-12"):
        target = artifacts / "hp0-readline-r19-run" / profile
        target.mkdir(parents=True)
        (target / "full.csv").symlink_to(R19 / ("readline-" + profile) / "full.csv")
    board = artifacts / "board/khh2"
    board.mkdir(parents=True)
    (board / "result.json").symlink_to(KHH2)
    subprocess.run([sys.executable, study / "study.py"], stdout=subprocess.DEVNULL, check=True)
    observed = json.loads((study / "result.json").read_text())
    expected = json.loads((original / "result-public.json").read_text())
    for key in ("r19", "khh2"):
        del observed["inputs"][key]
        del expected["inputs"][key]
    assert observed == expected
    corrected = HERE / "study-corrected"
    shutil.copyfile(corrected / "study2.py", study / "study2.py")
    shutil.copyfile(original / "README.md", study / "README.md")
    partial = artifacts / "full16-lines1-24-12-run"
    partial.mkdir()
    (partial / "position-timing.csv").symlink_to(corrected / "position-timing.csv")
    oracle = json.loads((HERE.parents[2] / "gemma_board/evidence/ollama.json").read_text())
    ids = oracle["prompts"]["storage"]["response"]["context"]
    plan = artifacts / "storage16-lines1-24-12-run"
    plan.mkdir()
    (plan / "queue-plan.json").write_text(json.dumps({"prompt_ids": [2] + ids[:-16],
                                                     "expected_ids": ids[-16:]}))
    subprocess.run([sys.executable, study / "study2.py"], stdout=subprocess.DEVNULL, check=True)
    observed = json.loads((study / "result-v2.json").read_text())
    expected = json.loads((corrected / "result-v2.json").read_text())
    # The original v1 output binds workspace paths. The original full queue
    # plan includes private runner metadata. Only the two ID arrays have a
    # numerical role in this script. Every other input hash is reproducible.
    for key in ("v1_result", "queue_plan"):
        del observed["inputs_sha256"][key]["sha256"]
        del expected["inputs_sha256"][key]["sha256"]
    assert observed == expected
print("PASS original and corrected studies, including every numerical result")
