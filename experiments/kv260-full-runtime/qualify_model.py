import json,os,subprocess,sys,hashlib
from pathlib import Path
data=Path(sys.argv[1]).resolve();qa=Path(sys.argv[2]).resolve();model=Path(sys.argv[3]).resolve();report=Path(sys.argv[4])
ref=json.loads((qa/'reference.json').read_text());prompts=json.loads((qa/'prompts.json').read_text())
runs=[]
for key in ('short','storage'):
    tag=data/(key+'-16-candidate')
    env=dict(os.environ,DYLD_LIBRARY_PATH=str(data/'model-backend'),PFL_ENABLE='0',KHH_ENABLE='0',FC_PROJECTION='model')
    p=subprocess.run([data/'capture',model,prompts[key],'16',tag],capture_output=True,env=env,timeout=500)
    tag.with_suffix('.log').write_bytes(p.stderr)
    assert p.returncode==0,p.stderr[-2048:]
    v=json.loads(p.stdout)
    for k in ('output_ids','prompt_ids','delivered_hex'):assert v[k]==ref[key][k],(key,k)
    lines=[l for l in p.stderr.splitlines() if l.startswith(b'FC_PROJECTION ')]
    assert len(lines)==16*127 and all(b'native_fallback=0' in l for l in lines)
    runs.append(dict(prompt=key,source='full_model_software_q40_projection_native_other_ops',prompt_tokens=len(v['prompt_ids']),decode_forwards=15,projection_calls=len(lines),candidate_commands=sum(int(l.split(b'commands=')[1].split()[0]) for l in lines),ids=v['output_ids'],delivered_sha256=hashlib.sha256(bytes.fromhex(v['delivered_hex'])).hexdigest(),all_ids_and_delivered_bytes_match=True))
    report.write_text(json.dumps(runs,indent=2)+'\n')
