"""Run the true KHH2 graph hook on macOS with explicit software test transports."""
from pathlib import Path
import os,subprocess,sys,shutil,json
here=Path(__file__).resolve().parent; full=here.parent
base,khh,model,out=map(lambda v:Path(v).resolve(),sys.argv[1:]);mac=base/'host-mac';out.mkdir(parents=True,exist_ok=True)
cpu=out/'tmp/ggml/src/ggml-cpu';cpu.mkdir(parents=True,exist_ok=True)
subprocess.run([sys.executable,khh/'prepare.py',out/'tmp',out/'head.c'],check=True)
# CPU includes its per-release KHH hook from the local overlay first.
for n in ('khh_cpu.inc','khh2_merge.h','khh2_user.h'):shutil.copyfile(cpu/n,out/n)
subprocess.run([sys.executable,here/'build_body4.py',mac,out],check=True)
for n in ('libllama.dylib','libggml.dylib','libggml-base.dylib'):shutil.copyfile(mac/'build/bin'/n,out/n)
for src,n in ((out/'head.c','head'),(here/'hybrid.c','router'),(here/'mock_leaf.c','leaf')):
    subprocess.run(['cc','-I'+str(out),'-O3','-dynamiclib',src,'-o',out/(n+'.dylib')],check=True)
env=dict(os.environ,DYLD_LIBRARY_PATH=str(out),DYLD_INSERT_LIBRARIES=f'{out}/router.dylib:{out}/head.dylib',FC_SCALAR_DSO=str(out/'leaf.dylib'),FC_FOUR_DSO=str(out/'leaf.dylib'),FC_PROJECTION='prg',KHH_ENABLE='1',KHH_VERIFY='0',FC_VERIFY='1',PFL_ENABLE='0',GEMMA_SAMPLER='neon',GEMMA_FLASH='auto',GEMMA_UBATCH='128',GEMMA_BATCH_THREADS='3',GGML_NO_BACKTRACE='1')
prompts=json.loads((base/'prompts.json').read_text());expected=json.loads((base/'reference.json').read_text());records=[]
for name in ('short','storage'):
    p=subprocess.run([mac/'client',model,'3',prompts[name],'16'],env=env,capture_output=True,timeout=480)
    (out/(name+'.log')).write_bytes(p.stderr)
    assert p.returncode==0,p.stderr[-1000:]
    result=json.loads(p.stdout)
    for k in ('output_ids','delivered_hex','prompt_ids'):assert result[k]==expected[name][k]
    counts={x:sum(1 for l in p.stderr.splitlines() if l.startswith(b'FC_ROUTE') and (b'route='+x.encode()+b' ') in l) for x in ('fifth_b8','four_b1')}
    gates=[l for l in p.stderr.splitlines() if l.startswith(b'FC_CHECK ')]
    assert len(gates)==126*17 and all(b'errors=0' in g for g in gates) and all(counts.values())
    heads=[dict(v.split(b'=') for v in l.split()[1:]) for l in p.stderr.splitlines() if l.startswith(b'KHH_HOOK ')]
    assert sum(int(h[b'calls']) for h in heads)==17 and all(int(h[b'errors'])==0 and int(h[b'fallback'])==0 for h in heads)
    records.append(dict(backend='KHH2 and both projection software models',prompt=name,
        returned_tokens=16,token_ids_match=True,delivered_bytes_match=True,sampled_q40=int(sum(int(g.split(b'samples=')[1].split()[0]) for g in gates)),tensor_checks=len(gates),KHH2_certified=17,route_counts=counts))
(out/'summary.json').write_text(json.dumps(records,indent=2)+'\n')
fault=subprocess.run([mac/'client',model,'3',prompts['short'],'1'],env=dict(env,FC_MOCK_CORRUPT='1'),capture_output=True,timeout=80)
assert fault.returncode!=0 and b'sample_q40_mismatch' in fault.stderr
(out/'negative.json').write_text(json.dumps(dict(software_injected_error='one Q40 bit',detected=True,delivered_tokens=0))+'\n')
