"""Emit four sampled Gemma Q8_0 head spans and independently computed results."""
import argparse
import base64
import hashlib
import importlib.util
import json
import random
import struct
from pathlib import Path

# Reuse the exact integer-ratio oracle from the validated two-port experiment.
spec = importlib.util.spec_from_file_location(
    "head_reference", Path(__file__).resolve().parents[1] / "kv260_hp_head/model.py")
reference = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reference)
PORTS = 4
ROWS = 8
VOCAB = 262_144
MASK = (1 << 64) - 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("capture_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    captures = json.loads((args.capture_dir / "q8-cases.json").read_text())
    metadata = json.loads((args.capture_dir / "measured.json").read_text())
    assert len(captures) == len(metadata["calls"]) == 32
    rng = random.Random(0x4B484832)
    with args.model.open("rb") as model, args.output.open("x") as vectors:
        if hashlib.file_digest(model, "sha256").hexdigest() != reference.MODEL_SHA:
            raise ValueError("wrong model hash")
        for call, capture in zip(metadata["calls"], captures):
            assert (call["prompt"], call["step"]) == (capture["prompt"], capture["step"])
            q8 = base64.b64decode(capture["q8"], validate=True)
            scales = call["activation_scales_f16_bits"]
            assert len(q8) == 640 and len(scales) == 20
            activation = b"".join(struct.pack("<H", scale) + q8[32*b:32*b+32]
                                  for b, scale in enumerate(scales))
            # Include true top-two and use a reproducible random sample from
            # the complete vocabulary. Partition IDs on this test are compact.
            winners = dict(call["q40_top2"])
            ids = list(winners)
            while len(ids) < PORTS * ROWS:
                word = rng.randrange(VOCAB)
                if word not in ids:
                    ids.append(word)
            rng.shuffle(ids)
            expected = []
            for port in range(PORTS):
                span = bytearray(activation + bytes(8))
                scores = []
                for word in ids[port * ROWS:(port + 1) * ROWS]:
                    model.seek(reference.EMBED_OFFSET + word * 680)
                    weights = model.read(680)
                    score = reference.score(weights, activation)
                    if word in winners:
                        assert score == winners[word], (word, score, winners[word])
                    scores.append(score)
                    span.extend(weights)
                for offset in range(0, len(span), 16):
                    print(span[offset:offset+16][::-1].hex(), file=vectors)
                expected.append(sum(scores) & MASK)
                for index in sorted(range(ROWS), key=lambda r: (-scores[r], r))[:4]:
                    expected.extend((port * ROWS + index, scores[index] & MASK))
            for value in expected:
                print(f"{value:x}", file=vectors)


if __name__ == "__main__":
    main()
