"""Validate the public evidence package. Numerical rerun with raw inputs is verify.py."""
import hashlib
import json
from pathlib import Path
here=Path(__file__).resolve().parent
for line in (here/'SHA256SUMS').read_text().splitlines():
    h,name=line.split('  ',1)
    if hashlib.sha256((here/name).read_bytes()).hexdigest()!=h:raise ValueError(name)
r=json.loads((here/'receipt.json').read_text());c=r['coordinate'];o=r['offline_reconstruction']
assert r['primary_replay']['short.proj.bin']=='395c176eb9babe053033d25f0d8b4b06e6f092937ead32eda273d683a66bf1f2'
assert (c['A53_Kcur'],c['A53_Kstore'],c['Mac_Kcur'],c['Mac_Kstore'])==('0x3eadafff','0x356d','0x3eadb000','0x356e')
assert c['s591_bytes_equal_to_pinned_A53']==6528 and c['s591_only_difference_offset']==2592
assert r['direct']['K']['a53_vs_mac_half_differences_indices']==[554]
assert r['direct']['V']['a53_vs_mac_half_differences_indices']==[]
assert o['fused_board']['vs_direct_A53_Kcur_F32_diff']==o['fused_board']['vs_direct_A53_Kstore_F16_diff']==o['fused_board']['vs_direct_A53_s591_Q8_bytes_diff']==0
assert r['captured_bytes']['s576.f32']==r['captured_bytes']['s580.input.f32']
assert r['captured_bytes']['s577.f32']==r['captured_bytes']['s582.input.f32']==r['captured_bytes']['s577.proj.f32']
assert 'boot_id' not in r
assert r['original_receipt_sha256']=='195fe0b658b8c773ed0332fd7912febc7025415763f865679a7f09ce0ce015f0'
assert r['mac_projection_sha256']=='bdaaa33e87b7cd50a0f44d4a8efc0652e02390083e2df53a12015f346b63945c'
fields=('vs_direct_A53_Kcur_F32_diff','vs_direct_A53_Kstore_F16_diff','vs_direct_A53_s591_Q8_bytes_diff')
assert tuple(o['only_k_fma'][key] for key in fields)==(8,0,0)
assert tuple(o['unfused_mac'][key] for key in fields)==(214,1,1)
print('PASS public acquisition bindings, K/V store receipt, 6,528-byte Q8 comparison and numerical oracle report')
