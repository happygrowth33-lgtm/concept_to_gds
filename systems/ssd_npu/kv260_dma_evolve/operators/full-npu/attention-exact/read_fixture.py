"""Read and sanity-check attention fixtures. Standard library only.

Record, little-endian: "GQA1"; int32 layer, step, heads, D, nkeys; float32 scale;
float32 q[heads*D]; uint16 keys[nkeys*D]; uint16 values[nkeys*D];
float32 runtime_out[heads*D]; float32 glibc_exp_out[heads*D].
"""
import json
import struct
import sys

def records(path):
    data = open(path, "rb").read()
    pos = 0
    while pos < len(data):
        assert data[pos:pos + 4] == b"GQA1", pos
        layer, step, heads, d, nkeys = struct.unpack_from("<5i", data, pos + 4)
        scale, = struct.unpack_from("<f", data, pos + 24)
        pos += 28
        def take(fmt, count):
            nonlocal pos
            out = struct.unpack_from(f"<{count}{fmt}", data, pos)
            pos += count * struct.calcsize(fmt)
            return out
        yield {"layer": layer, "step": step, "heads": heads, "D": d, "nkeys": nkeys, "scale": scale,
               "q": take("f", heads * d), "keys": take("H", nkeys * d), "values": take("H", nkeys * d),
               "runtime_out": take("I", heads * d), "glibc_exp_out": take("I", heads * d)}

if __name__ == "__main__":
    out = {}
    for path in sys.argv[1:]:
        recs = list(records(path))
        out[path] = {"records": len(recs), "layers": sorted({r["layer"] for r in recs}),
                     "steps": sorted({r["step"] for r in recs}),
                     "keys_min_max": [min(r["nkeys"] for r in recs), max(r["nkeys"] for r in recs)],
                     "values": sum(r["heads"] * r["D"] for r in recs),
                     "values_where_glibc_exp_differs": sum(a != b for r in recs for a, b in zip(r["runtime_out"], r["glibc_exp_out"]))}
    print(json.dumps(out, indent=2))
