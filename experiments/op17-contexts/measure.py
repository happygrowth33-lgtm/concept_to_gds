"""Run the tagged four-lane fused subsystem against the same independent oracles as the paired-head control."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SILICON = '692b0fa99a6774530a119c5d3be207e87f4090b2'
TAGGED = 'cd036aa36f9c72b5fc13fbd702cc7e0eecdffb8b'

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def main():
    parser = argparse.ArgumentParser()
    for name in ('build', 'capture', 'arena', 'gelu_table', 'out'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--bench', type=Path, default=HERE.parent/'op17-pair')
    args = parser.parse_args()
    build, out, bench = args.build.resolve(), args.out.resolve(), args.bench.resolve()
    out.mkdir()
    spec = importlib.util.spec_from_file_location('control', bench/'measure.py')
    control = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(control)
    files, binding = control.fixture(args.capture.resolve(), args.arena.resolve(), args.gelu_table.resolve())
    subprocess.run(['git','diff','--quiet',SILICON,'--','designs/gemma_q8_exact','designs/gemma_fused_ffn',
        'designs/gemma_resident_head','designs/kv260_live_prefill/rtl/kv_hp_reader.v'], cwd=ROOT, check=True)
    dot = HERE.parent/'op16-contexts/op16_context_dot.sv'
    subprocess.run(['git','diff','--quiet',TAGGED,'--',str(dot)], cwd=ROOT, check=True)
    for name in ('gelu_groups.hex','gelu_shapes.hex'):
        require(sha(build/name) == sha(ROOT/'designs/gemma_fused_ffn/rtl'/name), 'staged ROM '+name)
    binary = build/'obj/Vop17_pair'
    runs, negatives = [], []
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        for name, data in files.items():
            (tmp/name).write_bytes(data)
        def simulate(mode):
            return subprocess.run([binary,tmp,'1',str(mode)],cwd=build,capture_output=True,text=True,timeout=120)
        for mode in range(3):
            proc = simulate(mode)
            (out/f'mode{mode}.log').write_text(proc.stdout + proc.stderr)
            require(proc.returncode == 0, f'mode {mode}: {proc.stderr}')
            rows = {k: [] for k in control.LAYOUT}
            for line in proc.stdout.splitlines():
                key, *values = line.split()
                if key in rows:
                    rows[key].append(dict(zip(control.LAYOUT[key].split(),map(int,values),strict=True)))
            result, = rows['RESULT']
            stages, ports, traffic = rows['STAGE'], rows['HP'], rows['TRAFFIC']
            require(result['pair']==1 and result['mode']==mode and result['b']==result['aw']==20 and result['w']==320, 'physical writes')
            require(len(ports)==4 and sum(p['activation_r'] for p in ports)==86, 'activation reads')
            require(len(traffic)==12 and all(p['r']==21760 for p in traffic), 'shard traffic')
            require(len(stages)==2 and stages[0]['last_b']<stages[1]['first_visible'],'serialized B fence')
            for stage in stages:
                require(stage['gate_last']<stage['up_first'] and stage['up_last']<stage['hidden_first'] and
                        stage['hidden_last']<stage['down_first'] and stage['down_last']<stage['first_visible'] and
                        stage['last_visible']<stage['last_b']<stage['head_retired'],'phase/fence order')
            runs.append({**result,'ports':ports,'phases':traffic,'stages':stages,**rows['CONTENTION'][0]})
            print('mode', mode, 'cycles', result['elapsed'], flush=True)
        for name, reason in [('hidden1','A53 GEGLU Q8 block mismatch'),('final1','A53 final output mismatch')]:
            corrupted=bytearray(files[name]);corrupted[-1]^=1
            (tmp/name).write_bytes(corrupted)
            proc=simulate(0)
            require(proc.returncode!=0 and reason in proc.stderr,'escaped mutation '+name)
            (tmp/name).write_bytes(files[name])
            negatives.append({'file':name,'last_byte_xor':1,'result':proc.stderr.strip()})
    receipt={'native_source':SILICON,'tagged_dot_source':TAGGED,'tagged_dot_sha256':sha(dot),
        'fixture_and_scoreboard_sha256':{n:sha(bench/n) for n in ('bench.cpp','stages.hpp','measure.py')},
        'binding':binding,'binary_sha256':sha(binary),'verilator':subprocess.check_output(['verilator','--version'],text=True).strip(),
        'runs':runs,'negatives':negatives,'each_run_comparisons':{'gate_fp32':4096,'up_fp32':4096,
        'geglu_product_fp32_from_a53_table':4096,'hidden_q8_blocks':128,'hidden_q8_bytes':4352,
        'down_trace_fp32':1280,'external_down_fp32':1280},'scope':'private fused descriptor, two positions, four tagged lanes, two GEGLU/Q8 bridges, one physical write interface'}
    (out/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')

if __name__=='__main__':
    main()
