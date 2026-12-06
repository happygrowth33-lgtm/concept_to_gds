"""Check sw/kv_q8_head.c against replay.py's independent expectations.

    python3 sw/test_head.py LIBRARY MODEL.gguf REPLAY_DIR
"""
import ctypes
import json
import mmap
import sys
from pathlib import Path


class Result(ctypes.Structure):
    _fields_ = [("top_valid", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("rows_done", ctypes.c_uint32),
                ("beats_in", ctypes.c_uint32), ("checksum", ctypes.c_uint64),
                ("top_index", ctypes.c_uint32 * 4), ("top_value", ctypes.c_int64 * 4)]


lib = ctypes.CDLL(sys.argv[1])
directory = Path(sys.argv[3])
expected = json.loads((directory / "expected.json").read_text())
rows, offset = expected["summary"]["rows"], expected["summary"]["tensor_offset"]
with open(sys.argv[2], "rb") as handle:
    image = mmap.mmap(handle.fileno(), 0, prot=mmap.PROT_READ)
weights = (ctypes.c_uint8 * (rows * 680)).from_buffer_copy(image[offset:offset + rows * 680])
max_scale = (ctypes.c_uint16 * 20)()
assert lib.kv_q8_head_max_scale(weights, rows, max_scale) == 0
assert list(max_scale) == expected["summary"]["max_scale_bits"], "max scale table differs"


def pack(tiles):
    array = (Result * len(tiles))()
    for slot, tile in zip(array, tiles):
        slot.top_valid, slot.flags = 15, tile["flags"]
        slot.rows_done, slot.beats_in, slot.checksum = tile["rows_done"], tile["beats_in"], tile["checksum"]
        for k, (value, index) in enumerate(tile["top"]):
            slot.top_value[k], slot.top_index[k] = value, index
    return array, (ctypes.c_uint32 * len(tiles))(*[tile["rows"] for tile in tiles])


certified = 0
for call in expected["calls"]:
    activation = (ctypes.c_uint8 * 680).from_buffer_copy((directory / (call["label"] + ".act")).read_bytes())
    radius = ctypes.c_uint64()
    assert lib.kv_q8_head_radius(max_scale, activation, ctypes.byref(radius)) == 0
    assert radius.value == call["radius_q40"], (call["label"], radius.value, call["radius_q40"])
    array, spans = pack(call["tiles"])
    token = ctypes.c_uint32(0xffffffff)
    verdict = lib.kv_q8_head_certify(array, spans, len(spans), radius, ctypes.byref(token))
    assert bool(verdict) == call["certified"]
    if verdict:
        assert token.value == call["expected_token"] == call["llama_argmax"]
        certified += 1
    # Tile order must not matter.
    swapped, swapped_spans = pack(call["tiles"][::-1])
    again = ctypes.c_uint32()
    assert lib.kv_q8_head_certify(swapped, swapped_spans, len(spans), radius, ctypes.byref(again)) == verdict
    assert not verdict or again.value == token.value

    # Each of these must force the CPU head.
    refusals = 0
    for change in ("flags", "rows_done", "beats_in", "top_valid", "tie", "window"):
        array, spans = pack(call["tiles"])
        best = max(range(len(spans)), key=lambda t: array[t].top_value[0])
        other = 1 - best
        gap = radius.value
        if change == "flags":
            array[other].flags = 1
        elif change == "rows_done":
            array[other].rows_done -= 1
        elif change == "beats_in":
            array[best].beats_in += 1
        elif change == "top_valid":
            array[other].top_valid = 7
        elif change == "tie":
            array[other].top_value[0] = array[best].top_value[0]
        elif change == "window":                   # exactly 2 * radius apart is not enough
            array[best].top_value[1] = array[best].top_value[0] - 2 * gap
        refusals += lib.kv_q8_head_certify(array, spans, len(spans), radius, ctypes.byref(token)) == 0
    assert refusals == 6, (call["label"], refusals)
    array, spans = pack(call["tiles"])
    best = max(range(len(spans)), key=lambda t: array[t].top_value[0])
    array[best].top_value[1] = array[best].top_value[0] - 2 * radius.value - 1
    array[1 - best].top_value[0] = array[best].top_value[1] - 1
    assert lib.kv_q8_head_certify(array, spans, len(spans), radius, ctypes.byref(token)) == 1

bad = (ctypes.c_uint16 * 20)(*max_scale)
bad[3] = 0x7c00
assert lib.kv_q8_head_radius(bad, activation, ctypes.byref(radius)) == -1
print(f"PASS: C radius and certificate matched the reference on {len(expected['calls'])} head calls; "
      f"{certified} certified with the expected token; 6 refusal cases per call")
