"""Bind op17 replay cases to the pinned GGUF, packed projection arena and native A53 capture."""
import argparse
import hashlib
import json
from pathlib import Path

MODEL = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
CAPTURE = "395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2"
INDEX = "db18abc5b35430e7fa8eaa7bfc738dd688c10bc97e185fee459a11179ad8b350"
MATRIX = 1392640


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as reader:
        return hashlib.file_digest(reader, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gguf", type=Path)
    parser.add_argument("tensor_manifest", type=Path)
    parser.add_argument("projections", type=Path, help="packed projection arena, read in place")
    parser.add_argument("native_index", type=Path)
    parser.add_argument("native_capture", type=Path)
    parser.add_argument("deck", type=Path, help="deck.json compiled by this revision")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.tensor_manifest.read_text())
    deck = json.loads(args.deck.read_text())
    segment = next(s for s in manifest["segments"] if s["name"] == "projections")
    assert manifest["model_sha256"] == deck["model_sha256"] == MODEL == file_digest(args.gguf)
    assert args.projections.stat().st_size == segment["length"] and file_digest(args.projections) == segment["sha256"]
    assert file_digest(args.native_index) == INDEX
    blob = args.native_capture.read_bytes()
    assert digest(blob) == CAPTURE
    tensors = {t["name"]: t for t in manifest["tensors"]}
    jobs = {(j["phase"], j["tensor"]): j for j in json.loads(args.native_index.read_text())["jobs"]}

    def record(job, key):
        data = blob[job[key+"_offset"]:job[key+"_offset"]+job[key+"_bytes"]]
        assert digest(data) == job[key+"_sha256"]
        return data

    # The deck must address the packed arena directly and leave no duplicate FFN arena.
    assert deck["arena_bytes"][0] == segment["length"] and deck["arena_bytes"][6] == 16
    ffn = {op["layer"]: op["words"] for op in deck["ops"] if op["words"][0] == 17}
    assert len(ffn) == 18 and not any(op["words"][0] in (6, 13) for op in deck["ops"])
    args.output.mkdir()
    rows, weights = [], {}
    with args.gguf.open("rb") as model, args.projections.open("rb") as arena:
        for layer in range(18):
            names = [f"blk.{layer}.ffn_{role}.weight" for role in ("gate", "up", "down")]
            gate, up, down = (tensors[name] for name in names)
            for tensor in (gate, up, down):
                assert tensor["segment"] == "projections" and tensor["length"] == MATRIX
                model.seek(tensor["source_offset"])
                arena.seek(tensor["offset"])
                source = model.read(MATRIX)
                assert source == arena.read(MATRIX) and digest(source) == tensor["sha256"]
                weights[tensor["name"]] = {"arena_offset": tensor["offset"], "gguf_offset": tensor["source_offset"],
                                           "sha256": tensor["sha256"]}
            words = ffn[layer]
            assert words[2:4] == [640, 640] and words[8:10] == [688+3*MATRIX, 2560]
            assert words[5] == (1 << 28) | gate["offset"] and words[6] == (1 << 28) | down["offset"]
            assert up["offset"] == gate["offset"]+MATRIX
            position = 0
            for phase in ("prefill", "decode"):
                g, u, d = (jobs[phase, name] for name in names)
                batch = g["batch"]
                assert batch == u["batch"] == d["batch"] and record(g, "input") == record(u, "input")
                parts = {"act": (record(g, "input"), 680), "gate": (record(g, "native_f32"), 8192),
                         "up": (record(u, "native_f32"), 8192), "hidden": (record(d, "input"), 2176),
                         "down": (record(d, "native_f32"), 2560)}
                for token in range(batch):
                    name = f"L{layer:02d}-{phase}-{token}"
                    case = args.output/name
                    case.mkdir()
                    for label, (data, size) in parts.items():
                        assert len(data) == batch*size
                        piece = data[token*size:(token+1)*size]
                        (case/(label+".bin")).write_bytes(piece.ljust(688, b"\0") if label == "act" else piece)
                    rows.append(f"{name} 17 {layer} 640 640 {gate['offset']} {down['offset']}\n")
                    position += 1
    # Two native projection shapes keep the shared op16 path under the same harness.
    for tensor_name, width, count in (("blk.0.attn_q.weight", 640, 1024), ("blk.0.attn_output.weight", 1024, 640)):
        job, tensor = jobs["decode", tensor_name], tensors[tensor_name]
        assert job["batch"] == 1 and job["K"] == width and job["rows"] == count
        name = "op16-"+tensor_name
        case = args.output/name
        case.mkdir()
        act = record(job, "input")
        (case/"act.bin").write_bytes(act.ljust((len(act)+15)//16*16, b"\0"))
        (case/"gate.bin").write_bytes(record(job, "native_f32"))
        rows.append(f"{name} 16 0 {width} {count} {tensor['offset']} 0\n")
    (args.output/"cases.tsv").write_text("".join(rows))
    receipt = {"model_sha256": MODEL, "projection_arena_sha256": segment["sha256"],
               "native_capture_sha256": CAPTURE, "native_index_sha256": INDEX,
               "deck_rom_sha256": deck["rom_sha256"], "ffn_cases": len(rows)-2, "op16_cases": 2,
               "gguf_bytes_equal_arena_bytes_for": len(weights), "weights": weights,
               "cases_sha256": digest((args.output/"cases.tsv").read_bytes())}
    (args.output/"fixtures.json").write_text(json.dumps(receipt, indent=2)+"\n")
    print(json.dumps({k: v for k, v in receipt.items() if k != "weights"}, indent=2))


if __name__ == "__main__":
    main()
