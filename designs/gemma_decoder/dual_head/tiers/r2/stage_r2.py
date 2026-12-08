"""Freeze Tier1/Tier2 dual-clock inputs from the exact completed scalar R2 source archive."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from stage_tier import select_inputs
import stage as dual

R2_TAR="f02db4b0d74e189701eb3d9f9c1e695faaa6603a4992c990b2645300dbad9f29"
R2_COMMIT="fb50247b35aa8a438bec6e1237e3c81d6463c0d1"
WRAPPER="25908a09c4a6cf561e78eb4405c2d0e699fd72b41de1d856fb9ca952ad33547e"
R40="e91cc8db5e3f880bbf3c7858d60a37bf649aef8c"
# Frozen R40 per-stage SHA256SUMS digests.
OLD_SUMS={
    "tier1-166.667":"7b81845f27554441a9955b2c29ad2bad1be41c2cc091f14f02eda0964a091f4b", "tier1-200":"3902355893db328ddf714e45f8a5767d7a26417dfb90545af6754ddb6cc8e781",
    "tier2-166.667":"668dbacddffaeac94c1f80210931cbb3547b7ad91aa0bed6cedec08b05d2fa82", "tier2-200":"d41317befe603b49af6d757f582da88be1a3ade1337e068d74384052890a71c1",
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(stage):
    return {p.relative_to(stage).as_posix():digest(p) for p in sorted(stage.rglob("*"))
            if p.is_file() and p!=stage/"SHA256SUMS"}


def manifest(stage):
    data=inventory(stage)
    (stage/"SHA256SUMS").write_text("".join(f"{sha}  {name}\n" for name,sha in data.items()))
    return data


def frozen_tar(stage,target):
    with tarfile.open(target,"w",format=tarfile.USTAR_FORMAT) as archive:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                name=p.relative_to(stage).as_posix()
                info=tarfile.TarInfo(name)
                info.size=p.stat().st_size
                info.mode=0o755 if p.name.endswith(".sh") else 0o644
                with p.open("rb") as f:
                    archive.addfile(info,f)


def build(source,out,freq,tier):
    key=f"{tier}-{freq}"
    if key not in OLD_SUMS or digest(source)!=R2_TAR:
        raise ValueError("Unknown R2 scalar archive or candidate")
    if out.exists():
        raise FileExistsError(out)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        tmp=Path(tmp)
        scalar=tmp/"scalar"
        scalar.mkdir()
        with tarfile.open(source) as tar:
            for member in tar:
                if not member.isfile() or Path(member.name).is_absolute() or ".." in Path(member.name).parts:
                    raise ValueError("Unexpected frozen member")
                dest=scalar/member.name
                dest.parent.mkdir(exist_ok=True,parents=True)
                with dest.open("xb") as f:
                    shutil.copyfileobj(tar.extractfile(member),f)
        stage=tmp/"stage"
        dual.stage(scalar,stage,freq,r2=True)
        selected,_=select_inputs(stage,tier)
        old=HERE.parent/"results"/(key+".sha256")
        if digest(old)!=OLD_SUMS[key]:
            raise ValueError("Changed original R40 reference manifest")
        firmware="kv260-gemma-img03-r2-"+key.replace(".","p")+"mhz"
        dual.change(stage/"package.sh","app=kv260-gemma-resident","app="+firmware)
        dual.change(stage/"resident.dts","kv260-gemma-resident.bit.bin",firmware+".bit.bin")
        dual.change(stage/"resident.dts","nexus,kv260-gemma-decoder-1.0","nexus,"+firmware+"-experimental")
        # Run the same source-side gate on the physical builder before it calls Vivado.
        shutil.copyfile(HERE/"verify_stage.py",stage/"verify_stage.py")
        dual.change(stage/"build.sh",'cd "$out"','python3 "$stage/verify_stage.py" "$stage"\ncd "$out"')
        meta=stage/"source-manifest.json"
        data=json.loads(meta.read_text())
        data.update(tier=tier,source_archive_sha256=R2_TAR,physical_source=R2_COMMIT,
                    observed_scalar_wrapper_sha256=WRAPPER,
                    r40_tier_source=R40,r40_tier_manifest_sha256=digest(old),
                    tier_inputs_sha256=digest(HERE.parent/"inputs.json"),
                    firmware_name=firmware,scalar_observed_ports=169,dual_required_ports=171,
                    eligible_for_deployment=False)
        data["rtl_input_sha256"].update(selected)
        meta.write_text(json.dumps(data,indent=2)+"\n")
        actual=manifest(stage)
        reference={name:h for h,name in (line.split(maxsplit=1) for line in old.read_text().splitlines())}
        different={name for name in set(actual)|set(reference) if actual.get(name)!=reference.get(name)}
        wanted={"board-ports.json","board-ports.txt","rtl/gemma_resident_top.v","build.sh","package.sh",
                "resident.dts","source-manifest.json","verify_stage.py"}
        if different!=wanted:
            raise ValueError(f"Unexpected R40 differences: {sorted(different^wanted)}")
        import verify_stage
        verify_stage.verify(stage)
        deliver=tmp/"deliver"
        deliver.mkdir()
        frozen_tar(stage,deliver/(key+".tar"))
        stage.rename(deliver/"stage")
        deliver.rename(out)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("r2_tar",type=Path)
    ap.add_argument("output",type=Path)
    ap.add_argument("frequency",choices=["166.667","200"])
    ap.add_argument("tier",choices=["tier1","tier2"])
    a=ap.parse_args()
    build(a.r2_tar.resolve(),a.output.resolve(),a.frequency,a.tier)
