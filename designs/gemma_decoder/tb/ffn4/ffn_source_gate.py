#!/usr/bin/env python3
"""Fail unless a prepared release actually integrates the four-port in-place FFN.

Checks the linked top, the compile list, the command ROM and the frozen
numeric sources. It does not replace the traffic gate in ffn_system.cpp.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

FROZEN = {
    "gemma_q8_exact.sv": "9de7d6f5bd17ab23215a1b2e36cb40af511bd2c04823bea51f53b454e2d09f04",
    "gemma_ffn_bridge.sv": "03a991a1d03176367811b5fd545a3181bbb87931dbec037653d239a0a489f065",
    "ffn_gelu_compact.sv": "52e4074e514f730f25e05c77ae3b5fd71d4ba3073aa2a99bab70bf37d57645d0",
    "ffn_div.sv": "3e262989ff0eb2d64e7ca275cc51c43d5220637900e4688baac6927269230cc3",
    "ffn_numeric.svh": "be380b467b662ff72e7fc116458a7fedfdbd72d994743fae687bb066c7de16be",
    "gelu_groups.hex": "c90dc242db4e559bb159e45ea4c39f273cb52ff9401ad13903e841484804c79e",
    "gelu_shapes.hex": "ae95bcb3e59c2718f22af421c40f529ef506b4992ffac3bc751dd20e4929a4d0",
    "pfl_fused_input.v": "cb1e73ddd894abde90eb4bf1a5743c880513e3d5e87135250220fb8d110313d8",
    "kv_hp_reader.v": "4a8e2e6456d280675827f05348b5155422d610a6e4f65fb6539ab4f9f1da9229",
    "gemma_body_writer.sv": "796a8abf5f0a3442918980e9d4a273c23e9b20c26e90935df747aa648009f721",
}
MATRIX = 1392640


def need(ok, message):
    if not ok:
        raise SystemExit("FFN integration gate: "+message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path, help="output of prepare_system.py")
    parser.add_argument("tensor_manifest", type=Path)
    args = parser.parse_args()
    receipt = json.loads((args.release/"source-manifest.json").read_text())
    deck = json.loads((args.release/"deck.json").read_text())
    tensors = {t["name"]: t for t in json.loads(args.tensor_manifest.read_text())["tensors"]}
    files = [Path(p) for p in receipt["compile_files"]]
    need(receipt["routing"] == {"native_projection": "shared-head-four-ports", "native_ffn": "shared-head-four-ports"},
         "release receipt does not route native FFN to the shared four-port engine")
    need(not any(p.name == "gemma_exact_ffn.sv" for p in files), "the HP2 FFN engine is still compiled")
    need(any(p.name == "gemma_ffn_pairs.sv" for p in files), "the four-port FFN pair store is not compiled")
    top = next(p for p in files if p.name == "gemma_decoder_kv260.sv").read_text()
    need(re.search(r"wire selected_head=cmd_op==14 \|\| cmd_op==16 \|\| cmd_op==17;", top) and
         re.search(r"wire selected_projection=cmd_op==6;", top), "op17 is not dispatched to the shared engine")
    need("ENABLE_EXACT_FFN(0)" in top and "ENABLE_EXACT_FFN(1)" not in top, "HP2 endpoint still builds an FFN mode")
    head = next(p for p in files if p.name == "gemma_resident_head.sv").read_text()
    need("cmd_src2" in head and "gemma_ffn_pairs" in head, "shared engine has no op17 path")
    by_name = {}
    for path in list(map(Path, receipt["hashes"])):
        by_name.setdefault(path.name, set()).add(hashlib.sha256(path.read_bytes()).hexdigest())
    for name, digest in FROZEN.items():
        need(by_name.get(name) == {digest}, f"frozen numeric or transport source changed: {name}")
    need(deck["arena_bytes"][6] == 16, "a fused FFN weight arena is still allocated")
    ffn = [op for op in deck["ops"] if op["words"][0] == 17]
    need(len(ffn) == 18 and not any(op["words"][0] == 13 for op in deck["ops"]), "wrong FFN descriptor set")
    for op in deck["ops"]:
        need(all(word >> 28 != 7 for word in op["words"][4:8]), "a descriptor addresses region seven")
    for op in ffn:
        layer, words = op["layer"], op["words"]
        gate, up, down = (tensors[f"blk.{layer}.ffn_{role}.weight"]["offset"] for role in ("gate", "up", "down"))
        need(words[2:4] == [640, 640] and words[5] == (1 << 28) | gate and words[6] == (1 << 28) | down and
             up == gate+MATRIX and words[8:10] == [688+3*MATRIX, 2560], f"layer {layer} FFN descriptor")
    print(json.dumps({"native_ffn": "shared-head-four-ports", "ffn_descriptors": len(ffn),
                      "ffn_weight_arena_bytes": 0, "reserved_region_seven_bytes": 16,
                      "saved_arena_bytes": 18*3*MATRIX, "frozen_sources": len(FROZEN),
                      "rom_sha256": deck["rom_sha256"]}, indent=2))


if __name__ == "__main__":
    main()
