#!/usr/bin/env python3
"""Extend a verified four-port fixture to a complete pinned native/Ollama request.

Requires the gguf Python package shipped with llama.cpp for the tokenizer table.
Reads the existing model arenas in place. Only small request-specific data is copied.
"""
import argparse
import json
from pathlib import Path
import re
import shutil

from gguf import GGUFReader
from ffn_system_fixture import BASE, HOLDOUT_NATIVE, HOLDOUT_OLLAMA, ollama_request, sha


def check(value, message):
    if not value:
        raise ValueError(message)


def piece(table, token):
    raw = table.parts[table.data[token]].tobytes()
    if re.fullmatch(rb"<0x[0-9a-fA-F]{2}>", raw):
        return bytes.fromhex(raw[3:5].decode())
    return raw.replace("▁".encode(), b" ")


def resolved(deck, positions):
    def addr(word):
        return BASE[(word >> 28)-1]+(word & 0xfffffff) if word >> 28 else 0

    for pos in range(positions):
        for row in deck["ops"]:
            index = row["id"]
            if not index and pos:
                continue
            op, labels, width, count, a, b, c, dst, rd, wr = row["words"]
            global_layer = (labels >> 16) & 1
            first = 0 if global_layer else max(0, pos-511)
            keys = pos+1-first
            src1 = addr(b)
            if op == 8:
                src1 += 1024*(pos+global_layer*deck["rope_positions"])
            if op == 11:
                rd += 1024*keys
            fields = (pos, index, op, labels & 255, labels >> 8 & 255, width, count,
                      addr(a), src1, addr(c), addr(dst), rd, wr, first, keys)
            yield " ".join(map(str, fields))+"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "deck_dir", "model", "native", "ollama", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--prompt", choices=("short", "storage", "holdout"), default="short")
    args = parser.parse_args()
    pinned = json.loads((args.base/"fixture.json").read_text())
    for name, digest in pinned["fixture_files_sha256"].items():
        check(sha(args.base/name) == digest, "base fixture hash mismatch: "+name)
    for arena in pinned["arenas"]:
        if arena["path"]:
            check(sha(Path(arena["path"])) == arena["sha256"], "arena hash mismatch: "+arena["name"])
    deck = json.loads((args.deck_dir/"deck.json").read_text())
    rom = args.deck_dir/"deck.hex"
    check(deck["model_sha256"] == pinned["model_sha256"] == sha(args.model), "model hash mismatch")
    check(deck["rom_sha256"] == pinned["rom_sha256"] == sha(rom), "ROM hash mismatch")
    check(rom.read_text() == "".join("".join(f"{w:08x}" for w in reversed(row["words"]))+"\n"
                                     for row in deck["ops"]), "decoded ROM differs")
    check((args.deck_dir/"deck.vh").read_bytes() == (args.base/"deck.vh").read_bytes(), "ROM constants differ")
    old = json.loads((args.base/"request.json").read_text())
    app = json.loads(args.native.read_text())
    ref = ollama_request(args.ollama, args.prompt)
    prompt, outputs = app["prompt_ids"], app["output_ids"]
    check(len(outputs) == 16 and not app["eog"] and app["threads"] == 3, "wrong native workload")
    check(ref["request"]["options"]["num_predict"] == ref["response"]["eval_count"] == len(outputs)
          and ref["response"]["context"] == prompt[1:]+outputs and prompt[0] == 2
          and ref["response"]["prompt_eval_count"] == len(prompt), "Ollama IDs differ")
    if args.prompt == "short":
        check(sha(args.native) == old["native_source_sha256"] and prompt == old["prompt_ids"]
              and outputs[:2] == old["expected_ids"], "archived A53 control differs from frozen fixture")
    if args.prompt == "holdout":
        check(sha(args.native) == HOLDOUT_NATIVE, "changed independent native holdout")
    expected_capture = HOLDOUT_OLLAMA if args.prompt == "holdout" else old["ollama_source_sha256"]
    check(sha(args.ollama) == expected_capture, "Ollama capture hash mismatch")
    vocab = GGUFReader(args.model).get_field("tokenizer.ggml.tokens")
    pieces = {i: piece(vocab, i).hex() for i in outputs}
    delivered = "".join(pieces[i] for i in outputs)
    check(delivered == ref["response"]["response"].encode().hex() == app["delivered_hex"], "reference bytes differ")
    old_count = len(old["prompt_ids"])+len(old["expected_ids"])-1
    check("".join(resolved(deck, old_count)) == (args.base/"expected.tsv").read_text(), "base descriptors differ")
    args.out.mkdir()
    for name in pinned["fixture_files_sha256"]:
        if name not in ("expected.tsv", "request.tsv", "request.json"):
            shutil.copyfile(args.base/name, args.out/name)
    request = dict(prompt_ids=prompt, expected_ids=outputs, expected_prefix_hex=delivered, pieces_hex=pieces,
                   warmup_last=deck["warmup_last_command"], gather_last=deck["last_command"], prompt=args.prompt,
                   native_source_sha256=sha(args.native), ollama_source_sha256=sha(args.ollama))
    (args.out/"request.tsv").write_text(" ".join(map(str, prompt))+"\n"+" ".join(map(str, outputs))
                                       +f"\n{request['warmup_last']} {request['gather_last']}\n")
    (args.out/"request.json").write_text(json.dumps(request, indent=2)+"\n")
    (args.out/"expected.tsv").write_text("".join(resolved(deck, len(prompt)+len(outputs)-1)))
    receipt = dict(model_sha256=pinned["model_sha256"], rom_sha256=pinned["rom_sha256"], arenas=pinned["arenas"],
                   base_fixture_sha256=sha(args.base/"fixture.json"), deck_sha256=sha(args.deck_dir/"deck.json"),
                   native_source_sha256=sha(args.native), ollama_source_sha256=sha(args.ollama),
                   fixture_files_sha256={p.name: sha(p) for p in sorted(args.out.iterdir())})
    (args.out/"fixture.json").write_text(json.dumps(receipt, indent=2)+"\n")


if __name__ == "__main__":
    main()
