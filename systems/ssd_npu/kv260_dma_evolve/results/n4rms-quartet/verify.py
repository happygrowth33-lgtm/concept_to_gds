"""Check exported receipts and optionally reconstruct the changed HDL and benches."""
from pathlib import Path
import argparse
import gzip
import hashlib
import json
import subprocess
import tempfile

here = Path(__file__).resolve().parent
def sha(data):
    return hashlib.sha256(data).hexdigest()

def load(file):
    return json.loads((here / file).read_bytes())

def reconstruct(repo, source, patch):
    base = source["public_base"]
    expected = source["reconstructed_files"]
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args])
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp)
        existing = git("ls-tree", "-r", "--name-only", base, "--", *expected).decode().splitlines()
        for path in existing:
            target = checkout / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(git("show", base + ":" + path))
        subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=checkout, input=patch, check=True)
        for path, digest in expected.items():
            assert sha((checkout / path).read_bytes()) == digest, path
        print(f"{len(expected)} changed source and test files reproduced on {base}.")

parser = argparse.ArgumentParser()
parser.add_argument("--repo", type=Path, help="existing clone containing the public base")
args = parser.parse_args()
r = load("receipt.json")
src = r["source"]
patch = gzip.decompress((here / "source.patch.gz").read_bytes())
assert sha(patch) == src["patch_uncompressed_sha256"]
assert r["elaboration"]["total_dot_instances"] == r["elaboration"]["shared_quartet_readers"] == 4
assert r["elaboration"]["total_hp_readers"] == 5
assert r["elaboration"]["active_vector_endpoint_sha256"] == r["stage"]["rms_endpoint_sha256"]
for entry in r["ffn"]["layers"]:
    h, f = entry["head"], entry["ffn"]
    assert (h["winner"], h["survivors"], h["fallback"]) == (2, 1, 0)
    assert (f["rd"], f["wr"], f["byte_diffs"]) == (4178608, 2560, 0)
assert [v["layer"] for v in r["ffn"]["layers"]] == [0, 17]
a = r["allocation"]
assert r["stage"]["host_contract"] == a["geometry"]
assert sum(size for name,size in a["arenas"]) == a["counts"]["concurrent_bytes"] == a["pages"]*a["page_bytes"] == 398884864
assert [a["counts"][k] for k in ("requested", "held", "verified", "released")] == [7]*4
assert a["probe_exit"] == a["wrapper_exit"] == 0
for file, key in [("probe.c", "probe_source_sha256"), ("cma_plan.h", "probe_header_sha256")]:
    assert sha((here / file).read_bytes()) == a[key]
layer = load("first-layer.json")
assert not layer["complete_request"] and layer["retirements"] == 33
assert set(layer["writes"]) == {str(i) for i in range(1,33)}
assert sum(c["bytes"] for c in layer["writes"].values()) == layer["matched_write_bytes"] == 53664
traffic = layer["matched_simulated_traffic"]
counts = traffic["aggregate"]
for name in ("r2","n4"):
    for key in ("read_bytes","write_bytes","clocks","AR","B"):
        field = name + "_" + key
        assert sum(op[field] for op in traffic["per_op"].values()) == counts[field]
assert counts["n4_clocks"] - counts["r2_clocks"] == 80
assert counts["n4_read_bytes"] - counts["r2_read_bytes"] == 512
assert counts["n4_AR"] - counts["r2_AR"] == 2
assert all(op["n4_clocks"] == op["r2_clocks"] for code,op in traffic["per_op"].items() if code!="2")
joined = load("joined-layer.json")
module = load("native-module.json")
assert sha((here / "joined-layer.json").read_bytes()) == "6414eaf854155cfa2568d4771542fbdbab3d760ab38e902297466a26a3974cc1"
assert joined["candidate_stage"] == module["candidate_manifest_sha256"] == r["elaboration"]["stage_manifest"]
assert joined["control_clocks"] == layer["sim_clocks"]
assert joined["bytes_verified"] == layer["matched_write_bytes"] and joined["generated_tokens"] == 0
assert joined["identical_ledger_hashes"]["writes.bin"] == r["first_layer_checks"]["writes_sha256"]
delta = joined["control_clocks"] - joined["candidate_clocks"]
assert delta == sum(op["saved"] for op in joined["per_opcode"].values()) == joined["per_opcode"]["4"]["saved"] == 11412
assert all(op["saved"] == 0 for code,op in joined["per_opcode"].items() if code != "4")
assert module["candidate_packet_sha256"] == r["stage"]["candidate_sha256"]
assert module["geometry_sha256"] == a["geometry"]
assert module["device_tree"]["compatible"] == r["elaboration"]["driver_compatible"]
assert module["target_crc_matches"] == 64 and module["approved_images"] == []
assert not module["loaded"] and not module["overlay_applied"]
print("PASS: matched joined first layer saved 11,412 clocks; native module and DT bind the same stage and geometry.")
print("PASS: 2 FFNs, 32 first-layer output blocks, 97,384 allocation pages, and one RMS stage change.")
if args.repo:
    reconstruct(args.repo, src, patch)
