"""Prepare pinned resident Gemma HDL, program ROM, includes and source manifest."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import prepare_gqa


def prepare(manifest, out):
    root = Path(__file__).resolve().parents[1]
    decoder = root / "gemma_decoder"
    subprocess.run(
        [sys.executable, str(decoder/"compile_program.py"), str(manifest), str(out),
         "--context", "2048", "--exact-body", "--exact-head", "--exact-ffn"], check=True
    )
    prepare_gqa.prepare(out/"gqa")
    fused = root / "gemma_fused_ffn/rtl"
    vector = root / "gemma_vector_ops/rtl"
    exact = root / "gemma_q8_exact/rtl"
    move = root / "gemma_tensor_move/rtl"
    for name in ("gelu_groups.hex", "gelu_shapes.hex"):
        shutil.copyfile(fused/name, out/name)
    if (move/"ffn_div.sv").read_bytes() != (fused/"ffn_div.sv").read_bytes():
        raise ValueError("shared FFN divider changed")
    common = vector/"hardfloat"
    for file in (exact/"hardfloat").glob("*.v"):
        if (common/file.name).exists() and file.read_bytes() != (common/file.name).read_bytes():
            raise ValueError(f"shared native HardFloat changed: {file.name}")
    includes = [out, out/"gqa", common, move, fused]
    files = []
    for settings in (decoder/"rtl", move, vector, common, out/"gqa",
                     root/"gemma_format_endpoint/rtl", root/"gemma_attention_endpoint/rtl",
                     fused, exact, root/"gemma_resident_head/rtl"):
        files.extend(sorted(settings.glob("*.v")) + sorted(settings.glob("*.sv")))
    files.remove(fused/"ffn_div.sv")
    files.append(exact/"hardfloat/iNToRecFN.v")
    pfl = root/"kv260_live_prefill/rtl"
    files.extend(pfl/name for name in ("kv260_live_prefill.v", "kv_hp_reader.v", "pfl_q8_block.v",
                                      "pfl_result_dma.v", "prefill_ws_proj.v", "prefill_ws_q40_lane.v",
                                      "prefill_ws_sdp_ram.v"))
    defines = ["GQA_FOLDED_EXP", "GQA_OUTPUT_LOOKAHEAD"]
    (out/"sources.f").write_text(
        "".join(f"+define+{name}\n" for name in defines) +
        "".join(f"+incdir+{folder}\n" for folder in includes) +
        "".join(f"{source}\n" for source in files)
    )
    material = files + [out/name for name in ("deck.hex", "deck.vh", "gelu_groups.hex", "gelu_shapes.hex")]
    for include in includes:
        material.extend(sorted(include.glob("*.vh"))+sorted(include.glob("*.vi"))+sorted(include.glob("*.svh")))
    receipt = {"source_top": "gemma_decoder_kv260", "bitstream_qualified": False,
               "includes": list(map(str,includes)), "defines": defines,
               "compile_files": list(map(str,files)), "op_mask": "0x00035ffe",
               "routing": {"native_projection": "shared-head-four-ports", "native_ffn": "shared-head-four-ports"},
               "ffn_weight_arena": "projections", "duplicated_ffn_arena_bytes": 0,
               "hashes": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in dict.fromkeys(material)}}
    (out/"source-manifest.json").write_text(json.dumps(receipt, indent=2)+"\n")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    prepare(args.manifest.resolve(), args.output.resolve())
