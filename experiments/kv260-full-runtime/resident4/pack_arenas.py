"""Bind the read-only arenas of the four-port package. No fused FFN copy is built.

The projection arena is used exactly as the parent GGUF packer wrote it, because
the ROM reads gate, up and down from it in place. Arena seven is 16 reserved
bytes owned and zeroed by the kernel, so it has no host source.
"""
import argparse
import importlib.util
import json
from pathlib import Path
from runtime import ARENAS, GEOMETRY, PROFILE, digest, require

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('native_tables', HERE.parent/'tables/verify.py')
tables_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tables_module)


def make(segments, board, out):
    out.mkdir(parents=True, exist_ok=True)
    tensors = json.loads((HERE.parent/'manifest.json').read_text())
    require(tensors['model_sha256'] == PROFILE['model_sha256'], 'tensor directory is for another checkpoint')
    packed = {s['name']: s for s in tensors['segments']}
    tables, receipt = tables_module.verified(board)
    require(receipt == PROFILE['lookup_receipt'], 'lookup tables differ from the pinned receipt')
    rope = out/'rope.bin'
    rope.write_bytes(tables['rope_local']+tables['rope_global'])
    sources = {'projections': segments/'projections.bin', 'vectors': segments/'vectors.bin',
               'head': segments/'head.bin', 'rope': rope}
    arenas = []
    for fixed in ARENAS:
        record = dict(fixed)
        if fixed['access'] == 'read_only':
            path = sources[fixed['name']]
            require(path.stat().st_size == fixed['bytes'], 'wrong size '+fixed['name'])
            actual = digest(path)
            require(actual == fixed['sha256'] and
                    (fixed['name'] == 'rope' or actual == packed[fixed['name']]['sha256']),
                    'payload hash mismatch '+fixed['name'])
            record['source'] = str(path.resolve())
        arenas.append(record)
    require(not (out/'fused.bin').exists(), 'a fused FFN copy is present in a four-port arena directory')
    private = {'package': PROFILE['package'], 'geometry_sha256': GEOMETRY, 'model_sha256': PROFILE['model_sha256'],
               'arenas': arenas, 'reserved_total_bytes': sum(a['bytes'] for a in ARENAS),
               'host_staged_bytes': sum(a['bytes'] for a in ARENAS if a['access'] == 'read_only'),
               'lookup_receipt': receipt, 'gelu_residency': PROFILE['gelu_residency']}
    (out/'arenas.json').write_text(json.dumps(private, indent=2)+'\n')
    return {**private, 'arenas': [{k: v for k, v in a.items() if k != 'source'} for a in arenas]}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('segments', 'board', 'out'):
        p.add_argument(name, type=Path)
    a = p.parse_args()
    print(json.dumps(make(a.segments, a.board, a.out), indent=2))
