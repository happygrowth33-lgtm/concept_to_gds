"""Verify the merged R15 build from frozen inputs through the programmable image."""
import hashlib
import json
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path

from . import physical_gates as gates
from runtime import (ARENA_BYTES, GEOMETRY, HW, IMMUTABLE_MASK, LINUX, PROFILE,
                     ROM, digest, read_deck, require)

HERE = Path(__file__).resolve().parent.parent
RTL = '45165b397e5f185daa53e842737ba80e8979da01'
PHYSICAL = '2cf813b7e2a0ae2dcc7f9c56e6829942937b95b7'
ARCHIVE = '49aef61d1f06221c705bef0f5b9ad36872a47e2d623a20f37a0d6f19b584e7f4'
GEOMETRY_PIN = 'bb13291aa503f69fe24be08556505ad81cd58f9a994e279ba963606ed8cb65e0'
APP = 'kv260-gemma-resident-ffn4'
JOB = 'resident-ffn4-rope-img01'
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
            'geometry_sha256': GEOMETRY, 'arena_bytes': ARENA_BYTES, 'immutable_mask': IMMUTABLE_MASK,
            'scheduled_op_mask': mask, 'connected_op_mask': HW['op_mask'], 'rope': manifest['rope']}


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
        expected = sorted(name+': OK' for name in sums)
        for log in (run/'source-verified.log', run/'remote-source-verified.log', out/'source-verified.log'):
            require(sorted(log.read_text().splitlines()) == expected, 'source verification incomplete: '+log.name)
        job = (run/'job.log').read_text().splitlines()
        require(len([x for x in job if x.startswith('FINISH ')]) == 1 and
                any(re.fullmatch(r'FINISH \S+ rc=0', x) for x in job) and
                any(x.startswith('remote /opt/vivado-installer/'+JOB+' guest_uptime_at_launch ') for x in job) and
                job[-1].startswith('PACKAGED-UNQUALIFIED '), 'physical run incomplete or wrong job')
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
        return {'schema': 'gde1-ffn4-postroute-v2', 'scope': 'fixture-only' if fixture else 'verified-physical-run',
                'source': source, 'payload': payload, 'physical': physical,
                'controller_sha256': {name: digest(run/name) for name in
                                      ('source-verified.log', 'remote-source-verified.log', 'source-manifest.json',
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
