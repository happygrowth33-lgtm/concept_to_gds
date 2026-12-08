"""Offline audit of the preexisting R39 witness, fixture contents and native scores."""
import hashlib
import json
import struct
import sys
from collections import Counter
from pathlib import Path


def digest(data):
    return hashlib.sha256(data).hexdigest()


root = Path(sys.argv[1])
here = Path(__file__).resolve().parent
fixture = root / "ffn4-exact-run/fixtures"
segments = root / "full-runtime-data/segments"
record = json.loads((here / "baseline/fixture-sha256.json").read_bytes())
for name, expected in record["fixtures_sha256"].items():
    assert digest((fixture / name).read_bytes()) == expected
assert digest((segments / "projections.bin").read_bytes()) == record["arena_sha256"]
weights = (segments / "head.bin").read_bytes()
assert digest(weights) == "f04e39f80b7a3c7a79a1d49782d7d271a0a625758f6d18693fa742fa6906701b"


def onehot_score(row):
    scale, code = struct.unpack_from("<eb", weights, row * 680)
    return scale * code


def audit(file, report):
    r = json.loads(report.read_bytes())
    expected_token = max(range(r["rows"]), key=onehot_score)
    assert r["onehot_expected_token"] == expected_token
    raw = file.read_bytes()
    assert digest(raw) == r["witness_sha256"]
    jobs = {}
    with file.open("rb") as stream:
        for label, op in r["ops"].items():
            header = stream.readline().decode().rstrip().split(",")
            assert header[0] == label and header[1] == "0"
            ar_and_aw = bytearray()
            hist = Counter()
            for port in op["ports"]:
                for kind, count in (("R", port["ar"]), ("W", port["aw"])):
                    beats = 0
                    for _ in range(count):
                        line = stream.readline()
                        side, index, addr, burst = line.decode().split()
                        addr, burst = int(addr), int(burst)
                        assert side == kind and int(index) == port["p"]
                        assert addr % 16 == 0 and 1 <= burst <= 16 and addr % 4096 + 16 * burst <= 4096
                        ar_and_aw.extend(line)
                        hist[kind] += 1
                        beats += burst
                    assert beats == port[kind.lower()]
            n = int(header[4])
            val = stream.read(n)
            if label.startswith("lm"):
                gold = struct.pack("<I", expected_token)
            else:
                gold = (fixture / label / ("down.bin" if label.startswith("L10") else "gate.bin")).read_bytes()
            assert val == gold
            jobs[label] = {"ordered_ar_aw_sha256": digest(ar_and_aw), "native_result_sha256": digest(val),
                           "accepted_read_bursts": hist["R"], "accepted_write_bursts": hist["W"], "result_bytes": n}
        assert not stream.read(1)
    return {"witness_sha256": digest(raw), "witness_bytes": len(raw), "jobs": jobs}


runs = root / "head-axi-absolute-r39-run"
proof = {}
for row_count, stem, inputs, reports in [(4096, "matrix", runs, here / "producer/results/orig"),
                                        (262144, "lm", runs / "mapped", here / "baseline")]:
    name = f"dual200-{row_count}-12-{stem}"
    proof[str(row_count)] = audit(inputs / (name + ".bin"), reports / (name + ".json"))
    for witness in inputs.glob(f"*-{row_count}-*-{stem}.bin"):
        assert digest(witness.read_bytes()) == proof[str(row_count)]["witness_sha256"]
print(json.dumps(proof, indent=2, sort_keys=True))
