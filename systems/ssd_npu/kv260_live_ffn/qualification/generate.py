"""Generate PFL1 board vectors from pinned captured graph and raw GGUF weights."""
import argparse
import hashlib
import json
import math
import struct
from fractions import Fraction
from pathlib import Path

ROW = 680
MANIFEST_SHA = '3bb038cb8e87fa38cc21e18aea1bb3b731b67114588210373b8634a558686144'


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def require(value, reason):
    if not value:
        raise ValueError(reason)


def score(w, a):
    total = 0
    for offset in range(0, ROW, 34):
        ws, *wq = struct.unpack_from('<e32b', w, offset)
        xs, *xq = struct.unpack_from('<e32b', a, offset)
        exact_scale = Fraction.from_float(ws) * Fraction.from_float(xs)
        total += math.floor((1 << 40) * exact_scale * sum(x*y for x, y in zip(wq, xq)))
    return total


def f32(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def quantize(row):
    values = struct.unpack('<640f', row)
    blocks = []
    for i in range(0, 640, 32):
        lanes = values[i:i+32]
        d = f32(max(map(abs, lanes)) / 127)
        inv = f32(1/d) if d else 0.
        blocks.append(struct.pack('<e32b', d, *(round(f32(x*inv)) for x in lanes)))
    return b''.join(blocks)


def capture_inputs(path, names):
    records = {}
    with path.open('rb') as f:
        while header := f.read(84):
            name, graph, width, n, height, ny = struct.unpack('<64s5i', header)
            name = name.rstrip(b'\0').decode()
            if graph == 0 and name in names:
                require((width,n,height,ny)==(640,28,2048,28), 'capture shape')
                records[name] = f.read(4*n*width)
            else:
                f.seek(4*n*width, 1)
            f.seek(4*ny*height, 1)
    require(set(records)==set(names), 'missing capture')
    require(len(set(records.values()))==1, 'gate/up input differs')
    return next(iter(records.values()))


def emit(out, acts, weights, sources, frozen=None):
    out.mkdir(exist_ok=True)
    payload = b''.join(a+bytes(8) for a in acts) + b''.join(weights)
    payload += bytes((-len(payload)) % 16)
    vals = [score(w, a) for w in weights for a in acts]
    if frozen is not None:
        require(vals == frozen, 'published independent oracle mismatch')
    (out/'input.bin').write_bytes(payload)
    (out/'expected.bin').write_bytes(struct.pack('<'+'q'*len(vals), *vals))
    names = ['input.bin','expected.bin']
    info = dict(batch=len(acts), rows=len(weights), offset=0, input_order='688-byte activation slots then contiguous 680-byte weight rows then zero fill to 16 bytes', output_order='little-endian signed int64 Q40, index=row*batch+token', oracle='Exact binary16 dyadic scales via Python Fraction, int dot32, floor per block, sum 20 terms', sources=sources, files={n:{'sha256':sha(out/n),'bytes':(out/n).stat().st_size} for n in names})
    (out/'manifest.json').write_text(json.dumps(info,indent=2)+'\n')
    names.append('manifest.json')
    (out/'SHA256SUMS').write_text(''.join(f'{sha(out/n)}  {n}\n' for n in names))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('fixture', type=Path)
    ap.add_argument('model', type=Path)
    ap.add_argument('capture', type=Path)
    ap.add_argument('ids', type=Path)
    ap.add_argument('out', type=Path)
    args = ap.parse_args()
    root = args.fixture
    require(sha(root/'manifest.json')==MANIFEST_SHA, 'changed upstream manifest')
    meta=json.loads((root/'manifest.json').read_text())
    for p, key in [(args.model,'model_sha256'), (args.capture,'native_capture_sha256'), (args.ids,'prompt_ids_source_sha256')]:
        require(sha(p)==meta[key], f'changed {key}')
    for name in ('activations.q8','expected.q40le','weights.q8'):
        require(sha(root/name)==meta['files'][name]['sha256'], f'changed {name}')
    names=list(meta['gguf_weight_tensor_file_offsets'])
    require(names==['blk.0.ffn_gate.weight','blk.0.ffn_up.weight'], 'wrong model tensors')
    raw=capture_inputs(args.capture,names)
    positions=list(range(8))
    ids=json.loads(args.ids.read_text())['prompt_ids']
    acts=[quantize(raw[t*2560:(t+1)*2560]) for t in positions]
    aq=(root/'activations.q8').read_bytes()
    require(acts==[aq[t*ROW:(t+1)*ROW] for t in positions], 'captured activation quantization mismatch')
    rows=[0,2048,2049]
    wq=(root/'weights.q8').read_bytes()
    weights=[]
    with args.model.open('rb') as f:
        for row in rows:
            f.seek(meta['gguf_weight_tensor_file_offsets'][names[row//2048]]+(row%2048)*ROW)
            weights.append(f.read(ROW))
    require(weights==[wq[r*ROW:(r+1)*ROW] for r in rows], 'raw GGUF mismatch')
    source={key:meta[key] for key in ('model_sha256','llama_cpp_commit','native_capture_sha256','prompt_ids_source_sha256','graph','phase','prompt','gguf_weight_tensor_file_offsets')}
    source.update(upstream_fixture_manifest_sha256=MANIFEST_SHA,source_token_positions=positions, source_token_ids=[ids[t] for t in positions], source_weight_rows=rows, packed_act_match=True, direct_gguf_match=True, frozen_oracle_match=True)
    ref=(root/'expected.q40le').read_bytes()
    frozen=[struct.unpack_from('<q',ref,8*(t*4096+r))[0] for r in rows for t in positions]
    emit(args.out/'real',acts,weights,source,frozen)

    # Tiny exact tests. First product floors -1/256 of a Q40 unit to -1.
    # Other rows probe sign extension and cancellation around signed extrema.
    def block(scale, lanes):
        return struct.pack('<e32b',scale,*lanes)
    a = block(2**-24,[1]+[0]*31)+block(0.125,[-128,127]*16)+bytes(34*18)
    w0 = block(-2**-24,[1]+[0]*31)+bytes(34*19)
    w1 = bytes(34)+block(0.125,[-128,127]*16)+bytes(34*18)
    w2 = bytes(34)+block(-0.125,[-128,127]*16)+bytes(34*18)
    big=(1<<34)*16*(128*128+127*127)
    emit(args.out/'directed',[a],[w0,w1,w2],{'type':'synthetic signed rounding and extrema'},[-1,big,-big])


if __name__ == '__main__':
    main()
