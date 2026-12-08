"""Produce private simulation inputs directly from the original KV260 A53 projection callback."""
import hashlib
import json
from pathlib import Path
import struct
import sys

def sha(data):
    return hashlib.sha256(data).hexdigest()

capture, arena, output = map(Path,sys.argv[1:])
output.mkdir(parents=True,exist_ok=True)
blob=capture.read_bytes()
assert sha(blob)=="395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2"
nodes=(capture.parent/'short.nodes.tsv').read_bytes()
assert sha(nodes)=="e971fb0cbc7cc6bc81d13a67882570839b41542b343dfb395e3dcd14d4b9531e"
source=[line.split("\t") for line in nodes.decode().splitlines() if line.startswith("0\t36\t")]
assert len(source)==1 and source[0][2:6]==["MUL_MAT","ffn_gate-0","f32","2048,6,1,1"]
assert source[0][7].startswith("0:blk.0.ffn_gate.weight:q8_0:640,2048,1,1:")
request=(capture.parent/'short.result.json').read_bytes()
assert sha(request)=="13c245460821be64067c674caa74a317d517fc0bfb213cad1c06648a2e09e559"
prompt=json.loads(request)['prompt_ids']
assert prompt==[2,818,5279,529,7001,563]
offset=0
while offset<len(blob):
    graph,step,k,rows,batch=struct.unpack_from('<5I',blob,offset)
    header_at=offset
    offset+=20
    activ=blob[offset:offset+batch*(k//32)*34]; offset+=len(activ)
    native=blob[offset:offset+batch*rows*4]; offset+=len(native)
    if (graph,step)==(0,36): break
else: raise ValueError("FFN gate capture missing")
assert (k,rows,batch)==(640,2048,6) and header_at==71072
with arena.open('rb') as f:
    f.seek(3133440); matrix=f.read(1392640)
assert sha(matrix)=="72fe9f67497a751221e1d186fdc90d9b26ba6ee3ae6cc7fc05908e996871135b"
weights=matrix[:16*680]
acts=[activ[pos*680:(pos+1)*680] for pos in range(2)]
golds=[native[pos*8192:pos*8192+64] for pos in range(2)]
def hexfile(name,data):
    assert len(data)%16==0
    (output/name).write_text(''.join(data[i:i+16][::-1].hex()+'\n' for i in range(0,len(data),16)))
hexfile('weights.hex',weights)
hexfile('activation.hex',b''.join(a+b'\0'*8 for a in acts))
hexfile('native.hex',b''.join(golds))
(output/'binding.json').write_text(json.dumps({'capture_sha256':sha(blob),'capture_record_header':header_at,
    'graph':graph,'step':step,'phase':'prefill','positions':[0,1],'prompt_ids':prompt,'request_sha256':sha(request),'graph_sha256':sha(nodes),
    'tensor':'blk.0.ffn_gate.weight','model_sha256':'e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881',
    'matrix_sha256':sha(matrix),'source_tensor_offset_in_packed_arena':3133440,'K':k,'native_rows':rows,
    'selected_rows':list(range(16)), 'weight_slice_sha256':sha(weights),
    'act_record_sha256':sha(activ),'output_record_sha256':sha(native),
    'selected_activation_sha256':[sha(a) for a in acts],'selected_f32_sha256':[sha(g) for g in golds]},indent=2)+'\n')
