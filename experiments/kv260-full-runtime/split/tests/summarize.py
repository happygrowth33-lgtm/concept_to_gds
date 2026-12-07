import hashlib,json,re,sys
from pathlib import Path
base=Path(sys.argv[1])
results={}
for key,mib in [('gguf',64),('packed',102),('demand',64)]:
    doc=json.loads((base/(key+'.json')).read_text())
    lines=(base/(key+'.log')).read_text().splitlines()
    def fields(line):
        return dict(tok.split('=',1) for tok in line.split()[1:])
    stages=[fields(l) for l in lines if l.startswith('FC_SPN_STAGE ')]
    jobs=[fields(l) for l in lines if l.startswith('FC_SPN_CMD ')]
    # First captured command is intentionally repeated after an injected short read.
    # Its successful retry has its own log line. Exclude that diagnostic from
    # trace totals after proving it has the same geometry and a handle hit.
    assert len(jobs)==253 and doc['commands']==252,(key,len(jobs))
    retry=jobs.pop(1)
    assert int(retry['hit'])==1 and int(retry['host_weight_bytes'])==0
    assert all(retry[k]==jobs[0][k] for k in ('tensor','act_bytes','weight_dma_bytes','output_bytes'))
    for j in jobs:
        assert int(j['hit'])+int(j['miss'])==1
        assert bool(int(j['host_weight_bytes']))==bool(int(j['miss']))
    assert sum(int(j['act_bytes'])+int(j['weight_dma_bytes']) for j in jobs)==doc['dma_input_bytes']
    assert sum(int(j['output_bytes']) for j in jobs)==doc['dma_output_bytes']
    if key=='packed':
        assert len(stages)==1 and int(stages[0]['resident'])==126
        assert int(stages[0]['host_weight_bytes'])==106536960
        assert all(int(j['hit'])==1 for j in jobs)
    else:
        assert any(int(j['miss']) for j in jobs)
    results[key]=dict(**doc,stage=stages,additional_short_read_retry=retry,hits=sum(int(j['hit']) for j in jobs),misses=sum(int(j['miss']) for j in jobs),
        streamed_or_first_upload_bytes=sum(int(j['host_weight_bytes']) for j in jobs),
        commands_sha256=hashlib.sha256((base/(key+'.log')).read_bytes()).hexdigest())
assert len({v['all_q40_sha256'] for v in results.values()})==1
print(json.dumps(results,indent=2))
