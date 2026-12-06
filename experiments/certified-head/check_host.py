"""Compile and replay the small integer-only host gate offline."""
import ctypes as C
import json
from pathlib import Path
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parent
data=json.loads((ROOT/'measured.json').read_text())
U16=C.c_uint16*20
with tempfile.TemporaryDirectory() as tmp:
    lib=Path(tmp)/'gate.so'
    subprocess.run(['cc','-std=c11','-Werror','-Wall','-Wextra','-fPIC','-shared',str(ROOT/'q40_gate.c'),'-o',str(lib)],check=True)
    dll=C.CDLL(str(lib))
    rad=dll.q40_head_radius
    rad.argtypes=(U16,U16,C.POINTER(C.c_uint64))
    rad.restype=C.c_bool
    gate=dll.q40_head_winner
    gate.argtypes=(C.c_bool,C.c_uint32,U16,U16,C.c_uint32,C.c_int64,C.c_uint32,C.c_int64,C.POINTER(C.c_uint32))
    gate.restype=C.c_bool
    maxima=U16(*data['weight_maxima_f16_bits'])
    for row in data['calls']:
        dx=U16(*row['activation_scales_f16_bits'])
        radius=C.c_uint64()
        assert rad(maxima,dx,C.byref(radius)) and radius.value==row['q40_radius']
        a,b=row['q40_top2']
        token=C.c_uint32()
        assert gate(True,262144,maxima,dx,*a,*b,C.byref(token))==row['q40_certified']
        assert token.value==row['token']
    def attempt(best,other,ctx=True,rows=262144):
        return gate(ctx,rows,maxima,dx,9,best,2,other,C.byref(token))
    assert not attempt(5,5) and not attempt(2*radius.value,0)
    assert attempt(2*radius.value+1,0) and token.value==9
    assert not attempt(2*radius.value+1,0,False) and not attempt(2*radius.value+1,0,rows=262143)
    assert attempt(2**63-1,-(2**63))
    assert not gate(True,262144,maxima,dx,9,10**15,9,-10**15,C.byref(token))
    assert not rad(maxima,U16(*([0x7e00]*20)),C.byref(radius))
    assert not rad(maxima,U16(*([0x7bff]*20)),C.byref(radius))
print('PASS host C certificate on 32 captured winners; strict equality, full signed range, duplicate ID, coverage, faults, invalid scale guards')
