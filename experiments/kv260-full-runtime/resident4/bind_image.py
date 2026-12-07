"""Inspect a physical run, package a reviewed release, or exercise the isolated fixture."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import generate
from release.binding import APP, HERE, JOB, encoded, freeze, verify_run
from runtime import GEOMETRY, LINUX, ROM, digest, require

NODE = '/fragment@1/__overlay__/gemma-decoder@a0800000'


def overlay(stage, target, image_digest, fixture):
    # Preserve the complete, frozen AFI, clock and register map. Replace only identity.
    source = (stage/'resident.dts').read_text()
    props = {'compatible': LINUX['compatible'], 'nexus,bitstream-sha256': image_digest,
             'nexus,rom-sha256': ROM['sha256'], 'nexus,geometry-sha256': GEOMETRY,
             'status': 'disabled' if fixture else 'okay'}
    source = source.replace('kv260-gemma-resident.bit.bin', APP+'.bit.bin')
    source = source.replace('compatible = "nexus,kv260-gemma-decoder-1.0";',
                            '\n                '.join(f'{k} = "{v}";' for k, v in props.items() if k != 'status'))
    source = source.replace('status = "okay";', f'status = "{props["status"]}";')
    dts = target.with_suffix('.dts')
    dts.write_text(source)
    subprocess.run(['dtc', '-@', '-I', 'dts', '-O', 'dtb', '-o', target, dts], check=True)
    for k, v in props.items():
        actual = subprocess.check_output(['fdtget', '-t', 's', target, NODE, k], text=True).strip()
        require(actual == v, 'compiled overlay mismatch: '+k)
    require(subprocess.check_output(['fdtget', '-t', 's', target, '/fragment@0/__overlay__', 'firmware-name'],
                                    text=True).strip() == APP+'.bit.bin', 'wrong programmed filename')


def package(archive, run, output, inputs, fixture):
    result = verify_run(archive, run, fixture)
    image_sha = result['payload']['bitstream_bin_sha256']
    os.environ.update(GD4_STAGE_ARCHIVE=str(archive.resolve()), GD4_PHYSICAL_RUN=str(run.resolve()))
    reviewed = generate.releases()
    if fixture:
        require(not reviewed, 'fixture requires an empty driver table')
    else:
        receipt_sha = hashlib.sha256(encoded(result)).hexdigest()
        require(any(r['bitstream_sha256'] == image_sha and r['verification_evidence_sha256'] == receipt_sha
                    for r in reviewed), 'image and gate result have no independent qualified release')
    require(not output.exists(), 'output already exists')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        stage = work/'stage'
        stage.mkdir()
        freeze(archive, stage)
        package_dir = work/'product'
        package_dir.mkdir()
        firmware = package_dir/('fixture-disabled' if fixture else APP)
        firmware.mkdir()
        overlay(stage, firmware/(APP+'.dtbo'), image_sha, fixture)
        (firmware/(APP+'.dts')).unlink()
        if not fixture:
            dest = firmware/(APP+'.bit.bin')
            shutil.copyfile(run/'out/image.bit.bin', dest)
            require(digest(dest) == image_sha, 'swapped programming image')
            (firmware/'shell.json').write_text('{"shell_type":"XRT_FLAT","num_slots":"1"}\n')
        subprocess.run([sys.executable, HERE/'package_arm.py', '--library', inputs.library, '--companions', inputs.companions,
                        '--out', package_dir/'runtime.tgz', '--driver-out', package_dir/'driver-source.tgz',
                        '--receipt', package_dir/'runtime-receipt.json'], check=True, stdout=subprocess.DEVNULL)
        (package_dir/'physical-receipt.json').write_bytes(encoded(result))
        hashes = ''.join(f'{digest(p)}  {p.relative_to(package_dir).as_posix()}\n'
                         for p in sorted(package_dir.rglob('*')) if p.is_file())
        (package_dir/'SHA256SUMS').write_text(hashes)
        package_dir.rename(output)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('inspect', 'package', 'fixture'))
    p.add_argument('--paths', type=Path, required=True, help='physical controller paths JSON')
    p.add_argument('--fixture-run', type=Path, help='explicit synthetic controller directory, fixture mode only')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--library', type=Path)
    p.add_argument('--companions', type=Path)
    a = p.parse_args()
    paths = json.loads(a.paths.read_bytes())
    archive = Path(paths['stage']['archive'])
    run = Path(paths['outputs_when_finished']['directory']).parent
    require(run.name == JOB and bool(a.fixture_run) == (a.action == 'fixture'), 'unexpected run name or fixture option')
    if a.action == 'inspect':
        result = verify_run(archive, run)
        with a.out.open('xb') as f:
            f.write(encoded(result))
        print('Physical receipt for independent review:', digest(a.out))
    else:
        require(a.library and a.companions, 'runtime packaging requires --library and --companions')
        package(archive, a.fixture_run or run, a.out, a, fixture=a.action == 'fixture')
        print(a.out)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as err:
        sys.exit(f'Binding refused: {err}')
