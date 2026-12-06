"""Replay one supplied DMA module using only parent-pinned supporting RTL and frozen vectors."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
PARENT = '58ad23338ec1bf8672c3d684c917ff2b2f6e0c12'
DMA = 'designs/kv_npu_dma/rtl/kv_npu_dma.v'
SUPPORT = [
    'designs/kv_npu_dma/tb/kv_npu_dma_tb.v',
    'designs/kv_npu_sram/rtl/kv_npu_sram.v',
    'designs/kv_npu_sram/rtl/kv_page_sram.v',
    'designs/kv_attention/rtl/kv_attention.v',
]

def sha(data):
    return hashlib.sha256(data).hexdigest()

def baseline(path):
    return subprocess.check_output(['git','show',f'{PARENT}:{path}'],cwd=HERE)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path)
    p.add_argument('--candidate',type=Path)
    args = p.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    metrics = {'parent':PARENT, 'suites':{}, 'status':'failed', 'median_four_page_cycles':None}
    t0 = time.monotonic()
    plan = json.loads((HERE/'contract.json').read_text())
    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            sources = []
            for src in [DMA,*SUPPORT]:
                data = args.candidate.read_bytes() if src == DMA and args.candidate else baseline(src)
                file = work/Path(src).name
                file.write_bytes(data)
                sources.append(file.name)
                if src == DMA:
                    metrics['rtl_sha256'] = sha(data)
            subprocess.run(['iverilog','-g2012','-s','kv_npu_dma_tb','-o','sim',*sources],cwd=work,check=True,timeout=20)
            for suite, spec in plan['vectors'].items():
                vec = HERE/'vectors'/f'{suite}.txt'
                assert sha(vec.read_bytes()) == spec['sha256']
                proc = subprocess.run(['vvp','sim',f'+vectors={vec}'],cwd=work,text=True,capture_output=True,timeout=20)
                log = proc.stdout + proc.stderr
                (args.output/f'{suite}.log').write_text(log)
                summary = re.findall(r'^PASS: (\d+ descriptors, \d+ results, \d+ errors, \d+ resets)$',log,re.M)
                if proc.returncode != 0 or summary != [spec['expected_summary']]:
                    raise ValueError(f'{suite} failed frozen descriptor/error/reset/result totals or RTL assertions')
                if suite == 'gemma':
                    rows = [dict(re.findall(r'(\w+)=(\w+)',line)) for line in log.splitlines() if line.startswith('RESULT ')]
                    four = [r for r in rows if r['pages']=='4']
                    if len(four)!=spec['four_page_cases']:
                        raise ValueError('unexpected workload population')
                    metrics['suites'][suite] = {'summary':summary[0], 'four_page_cases':len(four),
                        'median_source_last_cycle':statistics.median(int(r['source_last_cycle']) for r in four),
                        'median_cycles':statistics.median(int(r['cycles']) for r in four)}
                else:
                    metrics['suites'][suite] = {'summary':summary[0]}
            metrics.update(status='passed',median_four_page_cycles=metrics['suites']['gemma']['median_cycles'])
    except (AssertionError, ValueError, OSError, subprocess.SubprocessError) as e:
        metrics['error'] = type(e).__name__ + ' ' + str(e)
    metrics['verifier_wall_s'] = round(time.monotonic()-t0,3)
    (args.output/'metrics.json').write_text(json.dumps(metrics,indent=2)+'\n')
    print(json.dumps(metrics))
    return int(metrics['status'] != 'passed')

if __name__ == '__main__':
    raise SystemExit(main())
