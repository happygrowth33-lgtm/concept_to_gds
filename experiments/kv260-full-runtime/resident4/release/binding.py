"""Verify the merged R25 build from frozen inputs through the programmable image."""
import functools
import hashlib
import io
import json
import re
import subprocess
import tarfile
import tempfile
import sys
import zipfile
from pathlib import Path

from . import physical_gates as gates
from .read_lines import verify as verify_read_lines
from runtime import (ARENA_BYTES, GEOMETRY, HW, IMMUTABLE_MASK, LINUX, PROFILE,
                     ROM, digest, read_deck, require)

HERE = Path(__file__).resolve().parent.parent
RTL = '692b0fa99a6774530a119c5d3be207e87f4090b2'
PHYSICAL = 'cb952992c6248db7253c5cc91efaf6c4eefbde1d'
ARCHIVE = '0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec'
GEOMETRY_PIN = '482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc'
APP = 'kv260-gemma-resident-ffn4-m4-rl1'
JOB = 'resident-ffn4-rope-m4-img03'
EXTRA = ('stdout.log', 'placed-timing.rpt', 'synthesized-utilization.rpt', 'synthesized-hierarchy.rpt')


def encoded(doc):
    return (json.dumps(doc, indent=2, sort_keys=True, allow_nan=False)+'\n').encode()


def freeze(archive, stage):
    # No file from the live staging directory is executed. Its Python caches can change.
    with archive.open('rb') as stream:
        require(hashlib.sha256(stream.read()).hexdigest() == ARCHIVE, 'wrong physical source archive')
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode='r:') as tf:
            for member in tf:
                target = stage / member.name
                require(member.isfile() and target.resolve().is_relative_to(stage.resolve()) and
                        not target.exists(), 'non-regular, duplicate or escaping archive member')
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(tf.extractfile(member).read())
    sums = dict(line.split('  ', 1)[::-1] for line in (stage/'SHA256SUMS').read_text().splitlines())
    actual = {p.relative_to(stage).as_posix(): digest(p) for p in stage.rglob('*')
              if p.is_file() and p != stage/'SHA256SUMS'}
    require(sums == actual, 'archive file set or content differs from stage SHA256SUMS')
    return sums


@functools.lru_cache(maxsize=1)
def generated_gqa():
    """Rebuild the namespaced GQA from the immutable hardware Git object."""
    paths = ['designs/gemma_decoder/prepare_gqa.py', 'designs/gemma_gqa_attention/rtl/parallel',
             'designs/kv_exp_neg_f32/rtl', 'designs/kv_exp_neg_f32_folded/rtl']
    repo = subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], cwd=HERE, text=True).strip()
    data = subprocess.check_output(['git', 'archive', '--format=zip', RTL, *paths], cwd=repo)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(root)
        out = root/'generated'
        subprocess.run([sys.executable, root/paths[0], out], check=True)
        return {p.name: digest(p) for p in out.iterdir()}


def verify_source(stage):
    manifest = json.loads((stage/'source-manifest.json').read_bytes())
    require(GEOMETRY == GEOMETRY_PIN and HW['source_commit'] == RTL and
            manifest['source_commit'] == HW['physical_source_commit'] == PHYSICAL and
            HW['stage_archive_sha256'] == ARCHIVE and RTL in manifest['baseline_commits'] and
            manifest['rope']['fix_commit'] == HW['rope_fix_commit'], 'wrong RTL, physical source or geometry')
    subprocess.run(['git', 'merge-base', '--is-ancestor', RTL, PHYSICAL], cwd=HERE, check=True)
    for staged, orig in manifest['compiled_sources'].items():
        if orig.startswith('designs/'):
            blob = subprocess.check_output(['git', 'show', f'{RTL}:{orig}'], cwd=HERE)
            require((stage/staged).read_bytes() == blob, 'staged RTL differs from merged source: '+orig)
    m4 = manifest['m4']
    require(m4['hardware_commit'] == RTL and
            all(m4[k] == v for k, v in HW['attention'].items()) and manifest['defines'] == m4['defines'],
            'wrong M4 attention parameters')
    require(m4['read_lines'] == HW['local_transport']['read_lines'] == 1 and
            m4['attention_parent'] == '29b79f25c8cfccabf56875ad9622e35e278cac34', 'wrong HP0 read-line lineage')
    for path, object_id in m4['hardware_input_objects'].items():
        for commit in (RTL, PHYSICAL):
            require(subprocess.check_output(['git', 'rev-parse', f'{commit}:{path}'], cwd=HERE,
                                            text=True).strip() == object_id, 'M4 input tree differs: '+path)
    generated = generated_gqa()
    for staged, original in manifest['compiled_sources'].items():
        if original.startswith('generated/gqa/'):
            require(digest(stage/staged) == generated[Path(original).name], 'regenerated M4 RTL differs: '+staged)
    for name in sorted(set(generated) & set(manifest['include_files'])):
        require(digest(stage/'include'/name) == generated[name], 'regenerated M4 include differs: '+name)
    deck = read_deck(stage/'deck.json')
    mask = 0
    for op in deck['ops']:
        mask |= 1 << op['words'][0]
    require(deck['ops'][0]['words'][0] == 1 and mask == ROM['scheduled_mask'] == 0x35f3e and
            int(manifest['op_mask'], 16) == HW['op_mask'] == 0x35ffe and
            IMMUTABLE_MASK == 0x4e and ARENA_BYTES == manifest['arena_bytes'], 'opcode or arena binding')
    require((stage/'memory/deck.hex').read_bytes() == (HERE/'rom/deck.hex').read_bytes() and
            manifest['native_inputs']['routing'] == HW['routing'] and
            manifest['rope']['engine_sha256'] == HW['source_sha256'][manifest['rope']['engine']],
            'source ROM, routing or RoPE mismatch')
    return {'physical_commit': PHYSICAL, 'rtl_commit': RTL, 'archive_sha256': ARCHIVE,
            'source_manifest_sha256': digest(stage/'source-manifest.json'), 'roms': manifest['rom_files'],
            'm4': m4, 'hp0_read_lines': verify_read_lines(stage),
            'geometry_sha256': GEOMETRY, 'arena_bytes': ARENA_BYTES, 'immutable_mask': IMMUTABLE_MASK,
            'scheduled_op_mask': mask, 'connected_op_mask': HW['op_mask'], 'rope': manifest['rope']}


def check_extra_reports(out):
    for name in EXTRA:
        raw = (out/name).read_bytes()
        require(raw and gates.SYNTHETIC_MARKER not in raw and gates.SYNTHETIC_PART.encode() not in raw,
                'empty or synthetic supplementary report: '+name)


def verify_run(archive, run, fixture=False):
    out = run/'out'
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        sums = freeze(archive, stage)
        source = verify_source(stage)
        require((run/'source-manifest.json').read_bytes() == (stage/'source-manifest.json').read_bytes(),
                'controller manifest differs')
        require((run/'source-archive.sha256').read_text().split() == [ARCHIVE, 'source.tar'],
                'controller archive receipt differs')
        require((run/'remote-archive-verified.log').read_text().splitlines() == ['source.tar: OK'],
                'remote archive verification incomplete')
        expected = sorted(name+': OK' for name in sums)
        for log in (run/'source-verified.log', run/'remote-source-verified.log', out/'source-verified.log'):
            require(sorted(log.read_text().splitlines()) == expected, 'source verification incomplete: '+log.name)
        job = (run/'job.log').read_text().splitlines()
        require(len([x for x in job if x.startswith('FINISH ')]) == 1 and
                any(re.fullmatch(r'FINISH \S+ rc=0', x) for x in job) and
                any(x.startswith('remote /opt/vivado-installer/'+JOB+' guest_uptime_at_launch ') for x in job) and
                job[-1].startswith('PACKAGED-UNQUALIFIED '), 'physical run incomplete or wrong job')
        if not fixture:
            check_extra_reports(out)
        payload = gates.verify_payload(out, fixture)
        physical = gates.verify_routed_io_clocks_and_timing(stage, out, fixture, LINUX['compatible'])
        vivado = (out/'vivado.log').read_text()
        require(not re.search(r'^ERROR:', vivado, re.M), 'Vivado reported an error')
        for name in source['roms']:
            require(any(name in line and 'readmem' in line.lower() and 'success' in line.lower()
                        for line in vivado.splitlines() if line.startswith('INFO')), 'missing ROM read proof: '+name)
        hashes = physical['report_sha256']
        for name in EXTRA:
            require((out/name).stat().st_size > 0, 'empty evidence: '+name)
            hashes[name] = digest(out/name)
        origin_rows = (run/'origin.sha256').read_text().splitlines()
        expected_origin = {**{'out/'+name: sha for name, sha in hashes.items()},
                           'stage/SHA256SUMS': digest(stage/'SHA256SUMS')}
        require(sorted(origin_rows) == sorted(f'{sha}  {name}' for name, sha in expected_origin.items()),
                'source-container digest record differs from collected image or reports')
        require(hashes['image.bit.bin'] == payload['bitstream_bin_sha256'] and
                hashes['image.bit'] == payload['image_bit_sha256'], 'image changed during verification')
        return {'schema': 'gde1-ffn4-postroute-v4', 'scope': 'fixture-only' if fixture else 'verified-physical-run',
                'source': source, 'payload': payload, 'physical': physical,
                'controller_sha256': {name: digest(run/name) for name in
                                      ('source-verified.log', 'remote-source-verified.log', 'remote-archive-verified.log', 'source-manifest.json',
                                       'source-archive.sha256', 'job.log', 'origin.sha256')}}


def check_qualification(entry, archive, run):
    """A release table entry is an independent review of one specific complete gate result."""
    expected_rel = 'release/qualified/'+entry['verification_evidence_sha256']+'.json'
    require(entry['verification_evidence'] == expected_rel, 'qualified receipt must be content addressed')
    receipt = (HERE/expected_rel).read_bytes()
    require(hashlib.sha256(receipt).hexdigest() == entry['verification_evidence_sha256'],
            'qualified receipt checksum mismatch')
    result = verify_run(archive, run)
    require(encoded(result) == receipt, 'production evidence differs from reviewed receipt')
    require(entry['bitstream_sha256'] == result['payload']['bitstream_bin_sha256'] and
            entry['bitstream_bytes'] == result['payload']['bitstream_bin_bytes'], 'reviewed image mismatch')
    return result
