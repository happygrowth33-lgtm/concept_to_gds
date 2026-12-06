"""Apply frozen V1, then replay all byte-sized tags as a separate shadow check."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
DMA = 'designs/kv_npu_dma/rtl/kv_npu_dma.v'
SUPPORT = (
    'designs/kv_npu_dma/tb/kv_npu_dma_tb.v',
    'designs/kv_npu_sram/rtl/kv_npu_sram.v',
    'designs/kv_npu_sram/rtl/kv_page_sram.v',
    'designs/kv_attention/rtl/kv_attention.v',
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gate", type=Path, help="extracted exact V1 directory")
    parser.add_argument("output", type=Path, help="new shadow run directory")
    parser.add_argument("--candidate", required=True, type=Path)
    args = parser.parse_args()
    gate, output = args.gate.resolve(), args.output.resolve()
    plan = json.loads((HERE / 'plan.json').read_text())
    for line in (HERE / 'frozen-gate.sha256').read_text().splitlines():
        digest, name = line.split()
        if hashlib.sha256((gate / name).read_bytes()).hexdigest() != digest:
            parser.error(f"V1 artifact hash mismatch: {name}")
    output.mkdir()
    result = subprocess.run(
        [sys.executable, str(gate / 'verify.py'), str(output / 'v1'),
         '--candidate', str(args.candidate.resolve())], check=False, timeout=120,
    )
    v1 = json.loads((output / 'v1/metrics.json').read_text())
    if result.returncode != (v1['status'] != 'passed'):
        raise RuntimeError("V1 verifier exit status does not match its evidence")
    summary = {'frozen_v1': plan['frozen_v1'], 'v1_status': v1['status'],
               'rtl_sha256': v1['rtl_sha256'], 'shadow_status': 'failed'}

    if result.returncode == 0:
        first, *words = (HERE.parent / 'v1/tag-bit7-witness.txt').read_text().splitlines()
        header = first.split()
        if header[0] != '0' or header[2] != '4' or len(words) != 28:
            raise ValueError("expected a single legal four-page source snapshot")
        vectors = output / 'all-tags.txt'
        with vectors.open('w') as generated:
            for tag in range(256):
                header[4] = f'{tag:x}'
                print(' '.join(header), *words, sep='\n', file=generated)
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            baseline = [temp / Path(src).name for src in SUPPORT]
            for dest, src in zip(baseline, SUPPORT):
                dest.write_bytes(subprocess.check_output(
                    ['git', 'show', f"{plan['parent']}:{src}"], cwd=HERE,
                ))
            binary = temp / 'sim.vvp'
            subprocess.run(
                ['iverilog', '-g2012', '-s', 'kv_npu_dma_tb', '-o', str(binary),
                 str(args.candidate.resolve()), *map(str, baseline)], check=True, timeout=20,
            )
            run = subprocess.run(
                ['vvp', str(binary), f'+vectors={vectors}'], check=False,
                capture_output=True, text=True, timeout=20,
            )
        log = run.stdout + run.stderr
        (output / 'all-tags.log').write_text(log)
        observed = [int(tag) for tag in re.findall(r'^RESULT tag=(\d+)', log, re.M)]
        valid = (run.returncode == 0 and observed == list(range(256))
                 and 'PASS: 256 descriptors, 256 results, 0 errors, 0 resets' in log)
        summary.update(tag_sweep_status='passed' if valid else 'failed', checked_tags=len(observed),
                       tag_sweep_first_unchecked=len(observed) if not valid else None,
                       tag_sweep_vector_sha256=hashlib.sha256(vectors.read_bytes()).hexdigest())
        if valid:
            summary['shadow_status'] = 'passed'
    else:
        summary['tag_sweep_status'] = 'skipped_v1_rejection'
    (output / 'shadow.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary))
    return int(summary['shadow_status'] != 'passed')


if __name__ == '__main__':
    raise SystemExit(main())
