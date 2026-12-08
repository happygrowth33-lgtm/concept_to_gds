"""Rebuild the bounded HP0 embedding comparison and cross-check the R19 trace."""
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CAMPAIGN = HERE.parents[1]
REPO = CAMPAIGN / 'resident-ffn4-rope-m4-readline-physical'
TRACE = CAMPAIGN / 'hp0-readline-r19-run/24-12'
REV = '692b0fa99a6774530a119c5d3be207e87f4090b2'
COALESCER = HERE.parent / 'r25-coalescer-v2-review/source/write-coalescer-v2/gemma_write_coalescer2.v'
FILES = ['gemma_decoder/rtl/gemma_move_endpoint.sv','gemma_tensor_move/rtl/gemma_tensor_move.sv',
         'gemma_tensor_move/rtl/gemma_tensor_axi.sv','gemma_tensor_move/rtl/ffn_numeric.svh',
         'gemma_tensor_move/rtl/tensor_layout.svh']

def sha(data):
    return hashlib.sha256(data).hexdigest()

def trace_runs(rows, drain_reads):
    # An address-only upper bound. Optionally fence every logical read, including cache hits.
    # Keeps the descriptor, physical 4 KiB page and 16-beat AWLEN cap as mandatory boundaries.
    result = []
    current = []
    for pc, event, addr in rows:
        if event=='r':
            if drain_reads and current:
                result.append(current)
                current = []
            continue
        if current:
            prev_pc, prev_addr = current[-1]
            if pc != prev_pc or addr != prev_addr+16 or (addr>>12)!=(prev_addr>>12) or len(current)==16:
                result.append(current)
                current = []
        current.append((pc,addr))
    if current:
        result.append(current)
    return {'physical_b_if_early_enqueue_were_allowed':len(result),
            'run_length_histogram':{n:sum(len(g)==n for g in result) for n in sorted(set(map(len,result)))}}

BOUND_COALESCER = '82983e62fec6703821a8146b21f0286c1237502fe53e2675acacbe6da72edb5d'
BOUND_TRACES = {'decode-local.csv': '5fc911d9e73f6a3dcc0bf9cc004d3b9fd2016d039f7ac5750bedc5cdd1cfe895', 'axi.csv': 'b39de04b6ce6d7296152656d5ad71eb7f02bb58d648a40c49de426e638ae3704', 'full.csv': '1fc0746416ccb116065750078787041e8938e068817adc4417e736795f83193b', 'system-revision': 'a2647deb34d22839cb21dc62adb55f68eac76511c4a00968fe8bd496402d2cf5', 'native/deck.json': 'ee8505a7c1101c64a64fa0fd006c3b6c666645c4a9d732cbea044e999e940b43'}

def main():
    assert sha(COALESCER.read_bytes())==BOUND_COALESCER
    assert all(sha((TRACE/f).read_bytes())==digest for f,digest in BOUND_TRACES.items())
    with (TRACE/'decode-local.csv').open() as src:
        raw = list(csv.DictReader(src))
    demands=[(int(row['pc']),row['event'],int(row['address'])) for row in raw if row['event'] in ('w','r')]
    pc1=[(event,addr) for pc,event,addr in demands if pc==1]
    assert all(int(row['op'])==2 for row in raw if row['pc']=='1')
    with (TRACE/'axi.csv').open() as src:
        physical=[row for row in csv.DictReader(src) if row['position']=='6' and row['hp']=='0']
    local_pcs={pc for pc,_,_ in demands}
    rows=[r for r in physical if int(r['pc']) in local_pcs]
    physical_b=sum(int(r['b']) for r in rows)
    assert physical_b==sum(event=='w' for _,event,_ in demands)==sum(row['event']=='W' for row in raw)
    record=next(row for row in csv.reader((TRACE/'full.csv').read_text().splitlines()) if row[:4]==['retire','6','1','2'])
    profile=next(r for r in physical if r['pc']=='1')
    assert profile['b_min']==profile['b_max']=='12' and profile['first_min']==profile['first_max']=='24'
    deck=json.loads((TRACE/'native/deck.json').read_bytes())
    assert deck['ops'][1]['words']==[2,255,640,262144,0x30000000,0,0,0x40002000,688,2560]
    assert (TRACE/'system-revision').read_text().strip()==REV
    result={}
    logs={}
    hashes={}
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        for src in FILES:
            git_path='designs/'+src
            bound=subprocess.check_output(['git','show',REV+':'+git_path],cwd=REPO)
            assert (REPO/git_path).read_bytes()==bound
            (tmp/Path(src).name).write_bytes(bound)
            hashes[git_path]=sha(bound)
        compiled=tmp/'sim.vvp'
        subprocess.run(['iverilog','-g2012','-s','lifecycle','-I',str(tmp),'-o',str(compiled),str(HERE/'lifecycle.sv'),
                        *(str(tmp/Path(f).name) for f in FILES[:3]),str(COALESCER)],check=True)
        for mode,fault,name in [(0,0,'control'),(1,0,'immediate_drain_v2'),(2,0,'retire_only_drain_v2'),
                                (0,7,'control_failed_b7'),(1,7,'v2_failed_b7')]:
            out=subprocess.check_output(['vvp',str(compiled),f'+mode={mode}',f'+fail={fault}'],text=True)
            lines=out.splitlines()
            result_line=next(line for line in lines if line.startswith('RESULT '))
            result[name]={k:int(v) for k,v in re.findall(r'(\w+)=(\d+)',result_line)}
            demands_now=[(row[1],int(row[2])) for line in lines if line.startswith('demand ') for row in [line.split()]]
            payload=[line.split()[2] for line in lines if line.startswith('payload ')]
            assert all(re.fullmatch('[0-9a-f]{32}',word) for word in payload)
            assert demands_now==pc1[:len(demands_now)]
            logs[name]=(demands_now,payload)
            result[name]['logical_address_trace_sha256']=sha(json.dumps(demands_now,separators=(',',':')).encode())
            result[name]['physical_write_payload_sha256']=sha(bytes.fromhex(''.join(payload)))
    assert logs['control']==logs['immediate_drain_v2'] and logs['control'][0]==pc1
    assert logs['control_failed_b7']==logs['v2_failed_b7'] and logs['control_failed_b7'][1]==logs['control'][1][:7]
    actual=result['control']
    assert actual['cycles']==int(record[-1])
    assert all(actual[k]==int(profile[k]) for k in ('ar','r','aw','w','b'))
    for n in ('control_failed_b7','v2_failed_b7'):
        assert (result[n]['fault'],result[n]['b'],result[n]['confirmed_write_bytes'])==(1,7,96)
    assert result['retire_only_drain_v2']['completed']==0 and result['retire_only_drain_v2']['aw']==0
    groups={}
    for name,events in [('embedding',[(1,e,a) for e,a in pc1]),('decode_local',demands)]:
        nw=sum(e=='w' for _,e,_ in events)
        info={'logical_writes':nw,'measured_baseline_b':nw,'max_write_beats_per_b_preserving_single_reply':1,
              'address_only_ignoring_intervening_reads':trace_runs(events,False),
              'address_only_fencing_all_reads':trace_runs(events,True)}
        groups[name]=info
    proof={'canonical_rtl':REV,'bound_rtl_sha256':hashes,'testbench_sha256':sha((HERE/'lifecycle.sv').read_bytes()),
           'coalescer_v2_sha256':sha(COALESCER.read_bytes()),
           'trace_sha256':{f:sha((TRACE/f).read_bytes()) for f in ('decode-local.csv','axi.csv','full.csv','system-revision','native/deck.json')},
           'command':{'position':6,'pc':1,'op':2,'name':'embedding','token':9079,'size_elements':640,
                      'read_bytes_expected':688,'write_bytes_expected':2560,'read_payload':'synthetic address-derived non-private pattern',
                      'timing':'AR handshake to first R=24 cycles; WLAST handshake to B=12; no independent backpressure',
                      'measurement':'from endpoint command handshake to retirement, or 4995-cycle observation cutoff'},
           'recorded_full_system_pc1':{'cycles':int(record[-1]),'hp0':profile},
           'simulation':result,'geometry_bounds':groups}
    print(json.dumps(proof,indent=2))

if __name__=='__main__':
    if not __debug__:raise RuntimeError('run with assertions enabled')
    main()
