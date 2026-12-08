"""Assemble a sealed board directory from independently qualified FFN4 release products."""
import argparse
import hashlib
import json
import os
import shutil
import tarfile
import tempfile
from pathlib import Path

APP = "kv260-gemma-resident-ffn4-m4-rl1"
ROM = "c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4"
GEOMETRY = "482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc"
MODEL = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
CONTROL = {
    "affinity_client": "0a0e6fbe4c6392491b3c685a2ee746e34ef88f0bea3e5a28a19d73dc58387772",
    "libggml-base.so": "fb052f040b8576ab2b48dc71d804416041a0d366918baf6f073ebfcbb4f6ea1f",
    "libggml-cpu.so": "51329094f1c88b0c1bf744e628be9fe6e657222c867d50480aba66813c6711a1",
    "libggml.so": "0758b3beb6eb627fafd8c0c188c54d3e14b268355480f4c7b36e057e7cb27130",
    "libllama.so": "54b95d6b179e49514b2ae09bdc4de1ebd07468d975c7a1330b5fa9e67e710d99",
}
ORACLES = {"ollama.json": "7b613736c5a13d3abbb8983e87661b55bb9f404a45558d3c5c19fea908593957",
           "holdout.json": "9d7d80868ab35f613b1b18cc8c60abf6de61f40c37f6ca6ed209fe8ac6992ecd"}
HERE = Path(__file__).resolve().parent


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def copy(src, dst, digest=None):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    if digest:
        require(sha(dst) == digest, "hash mismatch: " + str(src))


def admit(product):
    receipt = read(product / "physical-receipt.json")
    require(receipt.get("scope") == "verified-physical-run", "physical review required; fixture refused")
    runtime = read(product / "runtime-receipt.json")
    require(receipt["schema"] == "gde1-ffn4-postroute-v4" and
            receipt["source"]["geometry_sha256"] == GEOMETRY and receipt["source"]["roms"]["deck.hex"] == ROM and
            runtime["package"] == "gde1-ffn4" and runtime["package_version"] == 4 and runtime["releases"] > 0 and
            (runtime["geometry_sha256"], runtime["rom_sha256"], runtime["model_sha256"]) == (GEOMETRY, ROM, MODEL),
            "wrong FFN4 release identity")
    return receipt, runtime


def assemble(a, dst):
    report, rt = admit(a.product)
    manifest = a.product / "SHA256SUMS"
    require(sha(manifest) == a.product_sha256, "independent product digest mismatch")
    accepted = set()
    for line in manifest.read_text().splitlines():
        digest, name = line.split("  ", 1)
        name = Path(name)
        require(not name.is_absolute() and ".." not in name.parts and name not in accepted, "invalid release member")
        require(sha(a.product / name) == digest, "product file hash mismatch: " + str(name))
        accepted.add(name)
    required = {Path("physical-receipt.json"), Path("runtime-receipt.json"), Path("runtime.tgz"),
                Path("driver-source.tgz"), *(Path(APP) / n for n in (APP+".bit.bin", APP+".dtbo", "shell.json"))}
    require(accepted == required, "unexpected release inventory")
    for name in ("physical-receipt.json", "runtime-receipt.json"):
        copy(a.product / name, dst / name)
    fw = a.product / APP
    for name in (APP + ".bit.bin", APP + ".dtbo", "shell.json"):
        copy(fw / name, dst / "firmware" / name)
    bit_hash = sha(dst / "firmware" / (APP + ".bit.bin"))
    require(report["payload"]["bitstream_bin_sha256"] == bit_hash, "wrong firmware")
    tgz = a.product / "runtime.tgz"
    require(sha(tgz) == rt["userspace"]["sha256"], "wrong userspace bundle")
    libdir = dst / "runtime"
    libdir.mkdir()
    with tarfile.open(tgz) as tf:
        members = tf.getmembers()
        require(len(members) == len(set(m.name for m in members)) and
                set(m.name for m in members) == set(rt["userspace"]["files"]) | {"SHA256SUMS"},
                "unexpected runtime archive members")
        for m in members:
            require(Path(m.name).name == m.name and m.isfile(), "invalid runtime member")
            with (libdir / m.name).open("xb") as f:
                shutil.copyfileobj(tf.extractfile(m), f)
    for name, digest in rt["userspace"]["files"].items():
        require(sha(libdir / name) == digest, "runtime member mismatch")
    releases = read(libdir / "release-allowlist.json")["releases"]
    rows = [r for r in releases if r["bitstream_sha256"] == bit_hash]
    require(len(rows) == 1 and rows[0]["verification_evidence_sha256"] == sha(dst / "physical-receipt.json") and
            rows[0]["geometry_sha256"] == GEOMETRY and rows[0]["rom_sha256"] == ROM and
            rows[0]["built_by"] and rows[0]["verified_by"] and rows[0]["built_by"] != rows[0]["verified_by"],
            "independent review binding absent")
    # The release owner builds the module against this exact source archive and target kernel.
    require(sha(a.product / "driver-source.tgz") == rt["kernel_source"]["sha256"], "wrong kernel source")
    copy(a.module, dst / "gde1_ffn4.ko", a.module_sha256)
    for name, digest in CONTROL.items():
        copy(a.client if name == "affinity_client" else a.baseline_libs / name, dst / "control" / name, digest)
    for name, digest in ORACLES.items():
        copy(a.oracles / name, dst / "oracles" / name, digest)
    copy(a.model, dst / "model.gguf", MODEL)
    private = read(a.arenas)
    profile = read(libdir / "profile.json")
    require(private["geometry_sha256"] == GEOMETRY and private["model_sha256"] == MODEL, "wrong arena geometry")
    for fixed, arena in zip(profile["arenas"], private["arenas"], strict=True):
        require(all(arena.get(k) == v for k, v in fixed.items()), "arena identity mismatch")
        if fixed["access"] == "read_only":
            source = a.arenas.parent / arena["source"]
            arena["source"] = f"data/{fixed['name']}.bin"
            copy(source, dst / arena["source"], fixed["sha256"])
        else:
            require("source" not in arena, "mutable arena has a host source")
    (dst / "arenas.json").write_text(json.dumps(private, indent=2) + "\n")
    for name in ("deploy.sh", "trial.py", "board_state.py"):
        copy(HERE / name, dst / name)
    if a.bracket_base:
        import bracket
        for name in ("bracket.sh", "bracket.py"):
            copy(HERE/name, dst/name)
        for name, (origin, expected) in bracket.INPUTS.items():
            copy(a.bracket_base/origin, dst/"khh2"/name, expected)
    for p in dst.rglob("*"):
        p.chmod(0o755 if p.is_dir() or p.name in ("deploy.sh", "affinity_client", "khb_quiescent") else 0o644)
    (dst / "SHA256SUMS").write_text("".join(f"{sha(p)}  {p.relative_to(dst)}\n" for p in sorted(dst.rglob("*")) if p.is_file()))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("product", "module", "client", "baseline-libs", "oracles", "model", "arenas", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--bracket-base", type=Path, help="include independently pinned incumbent files from this gemma-kv260 root")
    p.add_argument("--module-sha256", required=True)
    p.add_argument("--product-sha256", required=True)
    a = p.parse_args()
    require(not a.out.exists(), "output exists")
    with tempfile.TemporaryDirectory(dir=a.out.parent) as temp:
        work = Path(temp) / "payload"
        work.mkdir()
        assemble(a, work)
        os.rename(work, a.out)
    print("SHA256SUMS", sha(a.out / "SHA256SUMS"))
    print("deploy.sh", sha(a.out / "deploy.sh"))


if __name__ == "__main__":
    main()
