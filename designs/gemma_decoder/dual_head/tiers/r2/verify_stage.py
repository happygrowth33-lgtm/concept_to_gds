"""Pre-Vivado stage integrity check. An external manifest digest selects a specific release."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_adapter(top):
    clean=re.sub(r"/\*.*?\*/|//[^\n]*","",top,flags=re.S)
    fabric=re.search(r"gemma_resident_wrapper\s+fabric\s*\((.*?)\);",clean,re.S)
    decoder=re.search(r"\bdecoder\s*\((.*?)\);",clean,re.S)
    if not fabric or not decoder:
        raise ValueError("Missing fabric or decoder instance")
    def check(scope,name,value):
        if re.findall(r"\."+name+r"\s*\(\s*([^)]*?)\s*\)",scope)!=[value]:
            raise ValueError(f"Wrong connection on {name}, expected {value}")
    for lane in range(4):
        for ch in ("ar","aw"):
            for pin,value in (("lock","1'b0"),("qos","4'b0000"),("prot","3'b010")):
                check(fabric[1],f"hp{lane}_{ch}{pin}",value)
    for name,value in (("decoder_clk","clk"),("decoder_resetn","resetn"),("head_clk","head_clk"),("head_resetn","head_resetn")):
        check(fabric[1],name,value)
    for name in ("clk","resetn","head_clk","head_resetn"):
        check(decoder[1],name,name)


def verify(stage,expected=None):
    manifest=stage/"SHA256SUMS"
    if expected and digest(manifest)!=expected:
        raise ValueError("Wrong independently selected stage manifest")
    hashes={}
    for line in manifest.read_text().splitlines():
        sha,name=line.split(maxsplit=1)
        if name in hashes:
            raise ValueError("Duplicate manifest path")
        hashes[name]=sha
    members=list(stage.rglob("*"))
    if any(p.is_symlink() for p in members):
        raise ValueError("Symlink in stage")
    actual={p.relative_to(stage).as_posix():digest(p) for p in members if p.is_file() and p!=manifest}
    if actual!=hashes:
        raise ValueError("Stage inventory or member hash differs")
    meta=json.loads((stage/"source-manifest.json").read_text())
    if (meta["physical_source"]!="fb50247b35aa8a438bec6e1237e3c81d6463c0d1" or
        meta["source_archive_sha256"]!="f02db4b0d74e189701eb3d9f9c1e695faaa6603a4992c990b2645300dbad9f29" or
        meta["base_stage_sha256"]!="fe6a0f2a79b85710e3728991f59559d8b5ffe4cd45758f0b4960758782eee2ae" or
        meta["scalar_rtl"]!="692b0fa99a6774530a119c5d3be207e87f4090b2" or meta["eligible_for_deployment"] is not False):
        raise ValueError("Wrong R2 ancestry or release status")
    if meta["rtl_input_sha256"]!={p.name:digest(p) for p in (stage/"rtl").iterdir()}:
        raise ValueError("RTL provenance differs")
    ports=json.loads((stage/"board-ports.json").read_text())
    rows=[line.split() for line in (stage/"board-ports.txt").read_text().splitlines()]
    if len(ports)!=171 or len(rows)!=171 or {n:[io,int(w)] for n,io,w in rows}!=ports:
        raise ValueError("Wrong 171-port dual contract")
    for name in ("decoder_clk","decoder_resetn","head_clk","head_resetn"):
        if ports.get(name)!=["output",1]:
            raise ValueError("Wrong clock/reset port: "+name)
    for lane in range(4):
        for ch in ("ar","aw"):
            for pin,width in (("lock",1),("qos",4),("prot",3)):
                if ports.get(f"hp{lane}_{ch}{pin}")!=["input",width]:
                    raise ValueError("Wrong sideband declaration")
    check_adapter((stage/"rtl/gemma_resident_top.v").read_text())
    if meta["head_target_mhz"] not in (166.667,200) or meta["tier"] not in ("tier1","tier2") or meta["system_target_mhz"]!=125:
        raise ValueError("Unexpected tier or target clock")
    mhz=f'{meta["head_target_mhz"]:g}'
    name="kv260-gemma-img03-r2-"+meta["tier"]+"-"+mhz.replace(".","p")+"mhz"
    if meta["firmware_name"]!=name or ("app="+name+"\n") not in (stage/"package.sh").read_text():
        raise ValueError("Wrong package identity")
    overlay=(stage/"resident.dts").read_text()
    if f'firmware-name = "{name}.bit.bin"' not in overlay or f'compatible = "nexus,{name}-experimental"' not in overlay:
        raise ValueError("Wrong overlay identity")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stage",type=Path)
    ap.add_argument("--expected-manifest")
    a=ap.parse_args()
    verify(a.stage,a.expected_manifest)
    print("PASS R2 tier stage membership, identities, 171 port declarations and 24 HP ties")
