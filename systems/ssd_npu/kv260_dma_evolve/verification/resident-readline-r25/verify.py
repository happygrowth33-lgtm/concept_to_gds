"""Verify the R25 source, physical freeze, runtime, input and queue bindings."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
RTL = "692b0fa99a6774530a119c5d3be207e87f4090b2"
PHYSICAL = "cb952992c6248db7253c5cc91efaf6c4eefbde1d"
ARCHIVE = "0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec"


def need(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(name):
    return json.loads((HERE / name).read_text())


def hashes(path):
    return {name: pin for pin, name in (line.split("  ", 1) for line in path.read_text().splitlines())}


def verify(archive):
    profile = load("binding/profile.json")
    binding = load("binding/r25-binding.json")
    staged = load("staging/arena-staging-r25-img03-public.json")
    package = load("binding/r25-package.json")
    freeze = load("freeze/source-manifest.json")
    lineage = load("freeze/replay-inputs.json")
    queue = load("freeze/queue-cutoff.json")
    preflight = load("freeze/preflight.json")
    r19 = load("../hp0-readline-r19/stimulus/candidate-manifest.json")
    need(freeze["source_commit"] == staged["physical_source_commit"] == profile["hardware"]["physical_source_commit"] == PHYSICAL, "physical source")
    need(staged["hardware_source_commit"] == freeze["m4"]["hardware_commit"] == profile["hardware"]["source_commit"] ==
         lineage["rtl_revision"] == r19["source_revision"] == RTL, "RTL source")
    need(ARCHIVE == staged["physical_source_archive_sha256"] == profile["hardware"]["stage_archive_sha256"] ==
         binding["archive_sha256"] == queue["archive_sha256"] == preflight["repeated_archive_sha256"], "physical archive")
    need(staged["geometry_sha256"] == binding["geometry_sha256"] == package["geometry_sha256"], "geometry binding")
    need(staged["profile_sha256"] == sha((HERE / "binding/profile.json").read_bytes()) ==
         package["userspace"]["files"]["profile.json"], "runtime profile")
    need(package["package_version"] == profile["package_version"] == staged["package_version"] == 4, "version")
    need(package["releases"] == binding["committed_releases"] == binding["fixture_programming_images"] == 0, "release count")
    need(staged["total_payload_bytes"] == 289212928 and staged["board"]["transferred_payload_bytes"] == 0, "staged data")
    need(freeze["m4"]["read_lines"] == profile["hardware"]["local_transport"]["read_lines"] == 1, "HP0 transport disabled")
    need(lineage["source_manifest_sha256"] == r19["source_manifest_sha256"], "replay manifest")
    stage_files = hashes(HERE / "freeze/source-files.sha256")
    old_files = hashes(HERE.parent / "resident-ffn4-rope-m4/freeze/source-files.sha256")
    groups = ("rtl/", "memory/", "include/")
    new = {n:d for n,d in stage_files.items() if n.startswith(groups)}
    old = {n:d for n,d in old_files.items() if n.startswith(groups)}
    need(len(new)==78 and new.keys()==old.keys(), "staged source set")
    changed = sorted(n for n in new if new[n] != old[n])
    need(changed == preflight["changed_relative_to_img02"] == sorted(preflight["matches_replay_inputs"]), "four source changes")
    distinct = {row["staged_member"] for row in lineage["members"]}
    need(len(lineage["members"])==78 and len(distinct)==77 and set(changed)<=distinct, "independent replay scope")
    for row in lineage["members"]:
        need(new[row["staged_member"]] == row["sha256"], "replay source " + row["staged_member"])
    if archive:
        need(sha(archive.read_bytes()) == ARCHIVE, "reproduced archive digest")
        with tarfile.open(archive, "r:") as tf:
            members={m.name:sha(tf.extractfile(m).read()) for m in tf if m.isfile()}
        if any(k.startswith("./") for k in members):
            members={k.removeprefix("./"):v for k,v in members.items()}
        need(set(members)==set(stage_files)|{"SHA256SUMS"} and all(members[n]==h for n,h in stage_files.items()), "tar contents")
    print("PASS 78 replay inputs, 4 staged RTL changes, v4 package, input geometry and queued archive")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="also compare a regenerated source tar")
    verify(parser.parse_args().archive)
