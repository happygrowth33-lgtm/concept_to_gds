"""One-shot full Tier1 physical experiment after the production scalar verdict."""
import datetime
import gzip
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tarfile
import tempfile
import time

from check_run import HERE, REPORTS, digest, need, review

P = json.loads((HERE / "inputs.json").read_text())
PHYSICAL = Path("/Users/brian/Desktop/Project/Concept_To_GDS/build/kv260-gemma-dma-evolve/physical")
RUN = PHYSICAL / P["job"]
BASE = PHYSICAL / P["predecessor"]
OBS = PHYSICAL / P["observer"]
REMOTE = "/opt/vivado-installer/" + P["job"]
GUEST = ["limactl", "shell", P["guest"], "--"]
BOX = GUEST + ["nerdctl", "exec", "-i", P["container"]]
last = None


def emit(phase, detail):
    global last
    if (phase, detail) == last:
        return
    last = (phase, detail)
    doc = dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), phase=phase, detail=detail,
               owner_pid=os.getpid(), candidate="tier1-200", archive_sha256=P["stage_archive_sha"])
    text = json.dumps(doc, sort_keys=True) + "\n"
    with (RUN / "events.jsonl").open("a") as handle:
        handle.write(text)
    tmp = RUN / "status.tmp"
    tmp.write_text(text)
    tmp.replace(RUN / "status.json")
    print(text, end="", flush=True)


def command(args, **kwargs):
    return sp.check_output(args, **kwargs).decode().strip()


def has_vivado(listing):
    need(bool(listing.strip()), "empty guest process listing")
    for line in listing.splitlines():
        stat, comm = line.split(maxsplit=1)
        if not stat.startswith("Z") and comm.startswith(("vivado", "parallel_synth", "task_worker", "bootgen")):
            return True
    return False


def reserved():
    need(not (RUN / "HOLD").exists(), "owner HOLD present before dispatch")
    receipt = PHYSICAL / "resident-head-ooc-r25/release.json"
    need(digest(receipt) == P["ooc_receipt_sha"], "OOC disposition changed; owner must reevaluate")
    need(json.loads(receipt.read_text())["measured_periods"] == [], "new OOC result requires tier selection")


def predecessor_active():
    result = sp.run(["/bin/ps", "-p", "88161", "-o", "lstart=,command="], capture_output=True, text=True)
    if result.returncode == 1 and not result.stdout.strip():
        return False
    need(result.returncode == 0, "could not observe predecessor")
    row = " ".join(result.stdout.split())
    return row.startswith("Tue Dec 8 13:25:12 2026 ") and str(BASE) + "-stage/" in row


def check_verdict(doc, base, receipt, paths):
    need(doc["verdict"] == "PASSED_PRODUCTION_INSPECTION", "scalar verdict " + doc["verdict"])
    for key, value in {"run": str(base), "pid": 88161, "release_commit": P["inspector_commit"],
                       "source_archive_sha256": P["predecessor_archive_sha"],
                       "paths_sha256": P["predecessor_paths_sha"], "review": str(receipt),
                       "review_sha256": digest(receipt)}.items():
        need(doc.get(key) == value, "wrong scalar verdict " + key)
    need(digest(paths) == P["predecessor_paths_sha"], "wrong scalar paths")
    r = json.loads(receipt.read_text())
    need(r["scope"] == "verified-physical-run" and r["source"]["physical_commit"] == P["predecessor_physical"]
         and r["source"]["rtl_commit"] == P["scalar_rtl"] and r["source"]["archive_sha256"] == P["predecessor_archive_sha"],
         "wrong scalar physical scope or lineage")
    for key in ("source", "controller_sha256", "payload"):
        need(doc[key] == r[key], "scalar verdict disagrees on " + key)
    job = (base / "job.log").read_text().splitlines()
    finish = [line for line in job if line.startswith("FINISH ")]
    need(len(finish) == 1 and re.fullmatch(r"FINISH \S+ rc=0", finish[0]) and
         job[-1] == "PACKAGED-UNQUALIFIED " + str(base / "out/package"), "scalar did not finish successfully")


def inspect_scalar():
    paths = BASE.with_suffix(".paths.json")
    receipt = BASE / "review.json"
    doc = json.loads((OBS / "verdict.json").read_text())
    check_verdict(doc, BASE, receipt, paths)
    source = OBS / "reviewer"
    need(command(["git", "rev-parse", "HEAD"], cwd=source) == P["inspector_commit"] and
         not command(["git", "status", "--porcelain", "--untracked-files=all"], cwd=source), "inspector source changed")
    with tempfile.TemporaryDirectory() as tmp:
        verified = Path(tmp) / "review.json"
        sp.run([sys.executable, "-B", source / "experiments/kv260-full-runtime/resident4/bind_image.py", "inspect",
                "--paths", paths, "--out", verified], cwd=source, check=True)
        need(verified.read_bytes() == receipt.read_bytes(), "scalar production inspection replay differs")
    (RUN / "predecessor-receipt.json").write_text(json.dumps({
        "verdict_sha256": digest(OBS / "verdict.json"), "replayed_review_sha256": digest(receipt)}, indent=2) + "\n")


def select_stage():
    source = HERE.parent / "results/tier1-200.tar.gz"
    need(digest(source) == P["gzip_sha"], "wrong compressed candidate")
    archive = RUN / "source.tar"
    with archive.open("xb") as dest:
        dest.write(gzip.decompress(source.read_bytes()))
    need(digest(archive) == P["stage_archive_sha"], "wrong candidate archive")
    sp.run([sys.executable, "-B", HERE.parent / "check_archive.py", "tier1-200", archive], check=True)


def pin_environment():
    image = command(GUEST + ["nerdctl", "inspect", "--format", "{{.Image}}", P["container"]])
    need(image == P["image"], "container image drift")
    board_list = sp.check_output(BOX + ["bash", "-euo", "pipefail", "-c",
        'cd "$1"; test -z "$(find . -type l -print -quit)"; find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum',
        "check", P["board"]])
    manifest = RUN / "board-files.sha256"
    manifest.write_bytes(board_list)
    need(digest(manifest) == P["board_manifest_sha"], "board definitions changed")
    binary = command(BOX + ["sha256sum", *P["tool_files"]])
    need(sorted(binary.splitlines()) == sorted(f"{h}  {p}" for p, h in P["tool_files"].items()), "tool binary mismatch")
    (RUN / "tool-files.sha256").write_text(binary + "\n")


def guest_idle():
    return not has_vivado(command(GUEST + ["ps", "-eo", "stat=,comm="], timeout=30))


def wait_idle():
    samples = 0
    while samples < 3:
        reserved()
        try:
            idle = guest_idle()
        except (sp.SubprocessError, ValueError) as exc:
            idle = False
            emit("WAIT_GUEST", str(exc))
        samples = samples + 1 if idle else 0
        emit("WAIT_GUEST", f"{samples}/3 idle samples")
        if samples < 3:
            time.sleep(60)


def run_tool():
    # Both mkdir calls are exclusive. Crashed or aborted attempts leave their directories intact.
    sp.run(BOX + ["mkdir", REMOTE], check=True)
    wd = BOX + ["bash", "-euo", "pipefail", "-c"]
    with (RUN / "source.tar").open("rb") as archive:
        sp.run(wd + ['cd "$1"; cat > source.tar; mkdir stage; echo "$2  source.tar" | sha256sum -c -; '
                     'tar -xf source.tar -C stage; cd stage; echo "$3  SHA256SUMS" | sha256sum -c -; sha256sum -c SHA256SUMS',
                     "stage", REMOTE, P["stage_archive_sha"], P["stage_manifest_sha"]], stdin=archive, check=True,
               stdout=(RUN / "remote-source.log").open("xb"))
    reserved()
    if not guest_idle():
        wait_idle()
    reserved()
    need(guest_idle(), "competing guest tool appeared before launch")
    emit("LAUNCH", REMOTE)
    with (HERE / "run-container.sh").open("rb") as script, (RUN / "tool.log").open("xb") as log:
        call = GUEST + ["nerdctl", "exec", "-i", "-w", REMOTE, P["container"],
                        "/var/tmp/khh2-tini", "-s", "--", "bash", "-s", "--", P["board"]]
        rc = sp.run(call, stdin=script, stdout=log, stderr=sp.STDOUT).returncode
    emit("TOOL_EXIT", f"rc={rc}")
    (RUN / "tool.rc").write_text(str(rc) + "\n")
    collect(rc)
    need(rc == 0, f"Vivado build exited {rc}; see retained logs")


def collect(rc):
    out = RUN / "out"
    out.mkdir()
    # Separate digest and collection calls from the actual container.
    names = ["stage/SHA256SUMS", *["out/" + name for name in REPORTS]]
    if rc == 0:
        origin = sp.check_output(BOX + ["bash", "-eu", "-c", 'cd "$1"; shift; sha256sum "$@"', "origin", REMOTE, *names])
        (RUN / "origin.sha256").write_bytes(origin)
    listed = command(BOX + ["sh", "-c", 'cd "$1" && for f in *; do test -f "$f" && echo "$f"; done; exit 0',
                             "list", REMOTE + "/out"])
    for name in REPORTS:
        if name in listed.splitlines():
            with (out / name).open("xb") as dest:
                sp.run(BOX + ["cat", REMOTE + "/out/" + name], stdout=dest, check=True)
        else:
            need(rc != 0, "missing container output " + name)


def main():
    RUN.mkdir()
    emit("STAGED", "one-shot host controller has exclusive output directory")
    need(not command(["git", "status", "--porcelain", "--untracked-files=all"], cwd=HERE), "dirty queue source")
    (RUN / "controller-commit").write_text(command(["git", "rev-parse", "HEAD"], cwd=HERE) + "\n")
    (RUN / "inputs.json").write_bytes((HERE / "inputs.json").read_bytes())
    select_stage()
    dtc = Path(P["host_dtc"]["path"])
    need(digest(dtc) == P["host_dtc"]["sha256"], "host dtc drift")
    need(digest(OBS / "observe.py") == P["observer_sha"], "scalar observer source drift")
    reserved()
    while True:
        reserved()
        active = predecessor_active()
        if not active:
            failures = re.findall(r"^FINISH \S+ rc=([1-9]\d*)$", (BASE / "job.log").read_text(), re.M)
            need(not failures, "scalar physical build failed rc=" + ",".join(failures))
            if (OBS / "verdict.json").is_file():
                break
        emit("WAIT_SCALAR", "scalar controller active" if active else "awaiting independent scalar verdict")
        time.sleep(60)
    inspect_scalar()
    wait_idle()
    pin_environment()
    run_tool()
    receipt = review(RUN, P)
    with tempfile.TemporaryDirectory() as temp, tarfile.open(RUN / "source.tar") as archive:
        target = Path(temp)
        for name in ("package.sh", "resident.dts"):
            (target / name).write_bytes(archive.extractfile(name).read())
        need(digest(dtc) == P["host_dtc"]["sha256"], "host dtc changed during run")
        env = dict(os.environ, PATH=str(dtc.parent) + os.pathsep + os.environ["PATH"])
        sp.run(["bash", target / "package.sh", RUN / "out"], check=True, env=env)
    package = RUN / "out/package"
    need(digest(package / "kv260-gemma-img03-r2-tier1-200mhz.bit.bin") == digest(RUN / "out/image.bit.bin"),
         "experimental package bitstream mismatch")
    receipt["package_sha256s"] = {p.name: digest(p) for p in sorted(package.iterdir())}
    (RUN / "routed.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    emit("ROUTED_PENDING_REVIEW", "sealed experimental package; independent CDC/routed review required")


if __name__ == "__main__":
    try:
        main()
    except FileExistsError as exc:
        if exc.filename == str(RUN):
            sys.exit("one-shot output already claimed")
        emit("HOLD", repr(exc))
        raise
    except Exception as exc:
        emit("HOLD", repr(exc))
        raise
