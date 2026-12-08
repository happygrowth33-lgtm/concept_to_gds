#!/usr/bin/env python3
"""Rebind the frozen full-device request to a deck that reads FFN weights in place.

The request, watched native words, RoPE table and read-only arenas come unchanged
from an existing acceptance fixture. Only the command ROM, its expected resolved
descriptors and region seven change. Region seven becomes 16 unwritten bytes, so
any read of it fails in the DDR model.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

BASE = (0x01000000, 0x09000000, 0x10000000, 0x20000000, 0x30000000, 0x38000000, 0x40000000)


def sha(path):
    with path.open("rb") as reader:
        return hashlib.file_digest(reader, "sha256").hexdigest()


# The separately recorded suite holdout is a single Ollama request/response document.
HOLDOUT_OLLAMA = "9d7d80868ab35f613b1b18cc8c60abf6de61f40c37f6ca6ed209fe8ac6992ecd"
HOLDOUT_NATIVE = "73506c6a2f5bcded9992c8bb92f1cfe7e6c06188e00c13d4f9490b77f3f888b0"


def ollama_request(path, prompt):
    capture = json.loads(path.read_text())
    if prompt == "holdout":
        if sha(path) != HOLDOUT_OLLAMA:
            raise ValueError("changed independent holdout oracle")
        return capture
    return capture["prompts"][prompt]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_fixture", type=Path)
    parser.add_argument("deck", type=Path, help="directory with deck.json, deck.hex and deck.vh")
    parser.add_argument("new", type=Path)
    args = parser.parse_args()
    base = args.base_fixture.resolve()
    pinned = json.loads((base/"fixture.json").read_text())
    assert sha(base/"expected.tsv") == pinned["expectations_sha256"]
    assert sha(base/"request.json") == pinned["request_sha256"] and sha(base/"deck.hex") == pinned["rom_sha256"]
    deck = json.loads((args.deck/"deck.json").read_text())
    rom = args.deck/"deck.hex"
    data = deck["ops"]
    assert deck["model_sha256"] == pinned["model_sha256"] and sha(rom) == deck["rom_sha256"]
    assert rom.read_text() == "".join("".join(f"{w:08x}" for w in reversed(row["words"]))+"\n" for row in data)
    assert (deck["rope_positions"], deck["warmup_last_command"], deck["last_command"]) == (2048, 542, 545)
    assert deck["arena_bytes"][6] == 16 and deck["arena_bytes"][:6] == [a["bytes"] for a in pinned["arenas"][:6]]
    old = {tuple(map(int, line.split()[:2])): line.split() for line in (base/"expected.tsv").read_text().splitlines()}
    args.new.mkdir()
    for source in sorted(base.iterdir()):
        if source.name.startswith(("watch", "request")):
            shutil.copyfile(source, args.new/source.name)
    shutil.copyfile(rom, args.new/"deck.hex")
    shutil.copyfile(args.deck/"deck.vh", args.new/"deck.vh")
    arenas = pinned["arenas"][:6]+[{"name": "reserved", "base": BASE[6], "bytes": 16, "path": None, "sha256": None}]
    for arena in arenas[:6]:
        assert arena["path"] is None or sha(Path(arena["path"])) == arena["sha256"]
    (args.new/"arenas.tsv").write_text("".join(
        f"{a['name']}\t{a['base']}\t{a['bytes']}\t{a['path'] or '-'}\n" for a in arenas))

    def addr(word):
        region = word >> 28
        return BASE[region-1]+(word & ((1 << 28)-1)) if region else 0

    prompt = json.loads((base/"request.json").read_text())["prompt_ids"]
    rows, changed = [], 0
    for position in range(len(prompt)+1):
        for row in data:
            op, labels, width, count, src0, src1, src2, dst, rd, wr = row["words"]
            if row["id"] == 0 and position != 0:
                continue
            global_layer = (labels >> 16) & 1
            first = 0 if global_layer else max(0, position-511)
            keys = position+1-first
            src1 = addr(src1)+(1024*(position+global_layer*deck["rope_positions"]) if op == 8 else 0)
            if op == 11:
                rd += 1024*keys
            fields = [position, row["id"], op, labels & 255, (labels >> 8) & 255, width, count, addr(src0), src1,
                      addr(src2), addr(dst), rd, wr, first, keys]
            before = list(map(int, old[position, row["id"]]))
            if op == 17:
                # Same command slot, activation, destination and byte counts; only the weight sources move.
                assert before[:8] == fields[:8] and before[10:] == fields[10:] and before[9] == 0
                assert BASE[0] <= fields[8] < BASE[0]+deck["arena_bytes"][0] > fields[9] >= BASE[0]
                changed += 1
            else:
                assert before == fields
            rows.append(" ".join(map(str, fields))+"\n")
    assert changed == 18*(len(prompt)+1)
    (args.new/"expected.tsv").write_text("".join(rows))
    receipt = {"model_sha256": deck["model_sha256"], "base_fixture_rom_sha256": pinned["rom_sha256"],
               "rom_sha256": deck["rom_sha256"], "request_sha256": sha(args.new/"request.json"),
               "expectations_sha256": sha(args.new/"expected.tsv"), "rebound_ffn_descriptors": changed,
               "arenas": arenas, "ffn_weight_arena_bytes_before": pinned["arenas"][6]["bytes"],
               "ffn_weight_arena_bytes_after": 0, "reserved_region_seven_bytes": 16,
               "fixture_files_sha256": {p.name: sha(p) for p in sorted(args.new.iterdir())}}
    assert receipt["request_sha256"] == pinned["request_sha256"]
    (args.new/"fixture.json").write_text(json.dumps(receipt, indent=2)+"\n")
    print(json.dumps({k: receipt[k] for k in ("rom_sha256", "rebound_ffn_descriptors",
                                               "ffn_weight_arena_bytes_before", "reserved_region_seven_bytes")}))


if __name__ == "__main__":
    main()
