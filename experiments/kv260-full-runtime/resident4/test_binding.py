"""R25 integration replay. The controller, bitstream and reports here are synthetic."""
import argparse
import hashlib
import json
import shutil
import tarfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import bind_image
import generate
from release.binding import (ARCHIVE, EXTRA, GEOMETRY_PIN, JOB, check_extra_reports, check_qualification,
                             encoded, freeze, verify_run, verify_source)
from release.physical_gates import REQUIRED_VIVADO_FILES
from release.fixture import populate_synthetic_vivado_out
from runtime import digest, require


@contextmanager
def edit(path, new):
    old = path.read_bytes()
    path.write_bytes(new)
    try:
        yield
    finally:
        path.write_bytes(old)


def run(archive, input_bundle, out, refused_archives=()):
    out.mkdir(parents=True, exist_ok=False)
    stage = out/'stage'
    stage.mkdir()
    sums = freeze(archive, stage)
    controller = out/'explicit-fixture'
    controller.mkdir()
    reports = controller/'out'
    populate_synthetic_vivado_out(stage, reports)
    for name in EXTRA:
        (reports/name).write_text('SYNTHETIC_FIXTURE_DO_NOT_DEPLOY\n')
    origin = {f'out/{name}': digest(reports/name) for name in (*REQUIRED_VIVADO_FILES, *EXTRA)}
    origin['stage/SHA256SUMS'] = digest(stage/'SHA256SUMS')
    (controller/'origin.sha256').write_text(''.join(f'{v}  {k}\n' for k, v in origin.items()))
    for name in ('source-verified.log', 'remote-source-verified.log'):
        shutil.copyfile(reports/'source-verified.log', controller/name)
    shutil.copyfile(stage/'source-manifest.json', controller/'source-manifest.json')
    (controller/'remote-archive-verified.log').write_text('source.tar: OK\n')
    (controller/'source-archive.sha256').write_text(ARCHIVE+'  source.tar\n')
    (controller/'job.log').write_text('remote /opt/vivado-installer/'+JOB+' guest_uptime_at_launch 1\n'
                                      'FINISH fixture-time rc=0\nPACKAGED-UNQUALIFIED fixture\n')
    with tarfile.open(input_bundle) as tf:
        (out/'libresident.so').write_bytes(tf.extractfile('libresident.so').read())
    inputs = SimpleNamespace(library=out/'libresident.so', companions=input_bundle)
    fixture = out/'fixture-package'
    bind_image.package(archive, controller, fixture, inputs, True)
    receipt = json.loads((fixture/'physical-receipt.json').read_bytes())
    require(receipt['scope'] == 'fixture-only' and receipt['source']['geometry_sha256'] == GEOMETRY_PIN and
            receipt['source']['scheduled_op_mask'] == 0x35f3e and not list(fixture.rglob('*.bit.bin')) and
            not list(fixture.rglob('shell.json')), 'fixture became programmable')
    with tarfile.open(fixture/'driver-source.tgz') as tf:
        require(b'#define GD4_RELEASES 0' in tf.extractfile('release.h').read() and
                GEOMETRY_PIN.encode() in tf.extractfile('geometry.h').read(), 'packaged kernel mismatch')
    with tarfile.open(fixture/'runtime.tgz') as tf:
        profile = json.load(tf.extractfile('profile.json'))
        require(profile['hardware']['source_commit'] == receipt['source']['rtl_commit'] and
                not json.load(tf.extractfile('release-allowlist.json'))['releases'], 'packaged user mismatch')
    negatives = {}

    def rejected(label, fn, expects):
        try:
            fn()
        except (OSError, ValueError) as e:
            if expects not in str(e):
                raise
            negatives[label] = str(e).splitlines()[0]
            return
        raise AssertionError(label+' was accepted')

    def check():
        verify_run(archive, controller, True)

    extra_only = out/'supplementary-reports'
    extra_only.mkdir()
    for name in EXTRA:
        (extra_only/name).write_bytes(b'report without a fixture marker\n')
    check_extra_reports(extra_only)
    for name in EXTRA:
        with edit(extra_only/name, b'SYNTHETIC_FIXTURE_DO_NOT_DEPLOY\n'):
            rejected('fixture marker outside image: '+name, lambda: check_extra_reports(extra_only),
                     'synthetic supplementary report: '+name)
    legacy = {'49aef61d1f06221c705bef0f5b9ad36872a47e2d623a20f37a0d6f19b584e7f4': 'actual v2 source archive',
              '82a2610097f37e6a87d0de3e21fb44ff97e4c54b963604855d8f8c54e08d5191': 'superseded M4 img01 archive',
              '824a866efe8cecdf4fd559e930e0e135320a32f41e5a642b49557b9da05b9e3f': 'former v3 img02 archive'}
    for path in refused_archives:
        rejected(legacy[digest(path)], lambda: verify_run(path, controller, True), 'wrong physical source archive')
    rejected('production mode rejects fixture', lambda: verify_run(archive, controller), 'synthetic')
    rejected('no reviewed release', lambda: check_qualification({'verification_evidence_sha256': '0'*64,
             'verification_evidence': 'arbitrary-evidence.json'}, archive, controller), 'content addressed')
    with edit(controller/'source-archive.sha256', b'0  source.tar\n'):
        rejected('wrong controller archive receipt', check, 'controller archive')
    with edit(controller/'remote-archive-verified.log', b'source.tar: FAILED\n'):
        rejected('unverified remote archive', check, 'remote archive verification incomplete')
    with edit(controller/'job.log', (controller/'job.log').read_bytes().replace(b'rc=0', b'rc=1')):
        rejected('failed build', check, 'physical run incomplete')
    with edit(controller/'remote-source-verified.log', b'foo: OK\n'):
        rejected('incomplete remote verification', check, 'source verification incomplete')
    path = stage/'source-manifest.json'
    old = json.loads(path.read_bytes())
    for label, key, value in [('wrong physical commit', 'source_commit', 'f'*40),
                              ('wrong merged RTL commit', 'baseline_commits', ['f'*40])]:
        with edit(path, encoded({**old, key: value})):
            rejected(label, lambda: verify_source(stage), 'wrong RTL')
    rope = stage/'rtl/011_gemma_vector_ops.sv'
    with edit(rope, rope.read_bytes()+b'\n'):
        rejected('swapped RoPE RTL', lambda: verify_source(stage), 'staged RTL differs')
    for name, expect in [('rtl/039_gemma_gqa_attention.sv', 'RTL'), ('rtl/041_gqa_lane.sv', 'RTL'),
                         ('include/gqa_states.vh', 'include')]:
        candidate = stage/name
        with edit(candidate, candidate.read_bytes()+b'\n'):
            rejected('substituted M4 '+name, lambda: verify_source(stage), 'regenerated M4 '+expect+' differs')
    with edit(path, encoded({**old, 'm4': {**old['m4'], 'lanes': 8}})):
        rejected('eight attention lanes', lambda: verify_source(stage), 'wrong M4 attention parameters')
    wrapper = stage/'rtl/gemma_resident_top.v'
    before = b'gemma_decoder_kv260 decoder('
    require(before in wrapper.read_bytes(), 'missing wrapper parameter regression input')
    with edit(wrapper, wrapper.read_bytes().replace(before, b'gemma_decoder_kv260 #(.READ_LINES(0)) decoder(')):
        rejected('disabled physical-wrapper READ_LINES', lambda: verify_source(stage), 'read-line board_params')
    new_archive = out/'wrong-source.tar'
    new_archive.write_bytes(archive.read_bytes()+b'\0')
    rejected('one-byte archive change', lambda: verify_run(new_archive, controller, True), 'wrong physical source archive')
    for name, before, after, why in (
        ('timing.rpt', b'0.512', b'-0.512', 'timing summary failed'),
        ('route.rpt', b'fully routed nets............. :       91110', b'fully routed nets............. :       91109', 'incomplete or failed routing'),
        ('drc.rpt', b'Warning  |', b'Error  |', 'blocking Error'),
        ('vivado.log', b'gelu_shapes.hex', b'wrong.hex', 'missing ROM read'),
        ('vivado.log', b'CLOSED decoder min 0.041', b'CLOSED decoder min -0.041', 'non-positive CLOSED'),
        ('clocks.rpt', b'8.000 ', b'9.000 ', 'unexpected routed decoder clock'),
        ('generated_wrapper.v', b'csr_awaddr', b'csr_wrongaddr', 'failed Tcl BD port verification'),
    ):
        f = reports/name
        raw = f.read_bytes()
        require(before in raw, 'invalid negative test: '+str(before))
        with edit(f, raw.replace(before, after)):
            rejected(name+' '+why, check, why)
    image = reports/'image.bit.bin'
    swapped = b'x'*image.stat().st_size
    payload = reports/'payload.sha256'
    oldhash = digest(image).encode()
    with edit(image, swapped), edit(payload, payload.read_bytes().replace(oldhash, hashlib.sha256(swapped).hexdigest().encode())):
        rejected('rehashed swapped image', check, 'word-swapped')
    # An edited all-green report can change a passing run. A previously reviewed digest must detect that too.
    f = reports/'timing.rpt'
    with edit(f, f.read_bytes()+b'\n'):
        rejected('passing report modified after review', check, 'source-container digest record differs')
    # Substitute a second internally consistent pair (including a replacement payload.sha256).
    bit = reports/'image.bit'
    other_bit = bit.read_bytes()[:-4]+b'abcd'
    other_bin = image.read_bytes()[:-4]+b'dcba'
    other_sums = (hashlib.sha256(other_bit).hexdigest()+'  image.bit\n'+
                  hashlib.sha256(other_bin).hexdigest()+'  image.bit.bin\n').encode()
    with edit(bit, other_bit), edit(image, other_bin), edit(payload, other_sums):
        rejected('complete rehashed replacement .bit and .bin pair', check, 'source-container digest record differs')
    require(generate.releases() == [], 'persistent release table changed')
    summary = {'scope': 'offline synthetic reports and image, real frozen RTL archive and AArch64 library bytes',
               'archive_sha256': ARCHIVE, 'archive_members_hashed': len(sums), 'geometry_sha256': GEOMETRY_PIN,
               'positives': ['three exact properties read from compiled disabled overlay', 'routed gate checks',
                             'merged Git RTL including RoPE', 'packaged resident4 kernel and userspace'],
               'negative_cases': negatives, 'committed_releases': 0, 'fixture_programming_images': 0,
               'fixture_package_sha256sums': digest(fixture/'SHA256SUMS')}
    (out/'result.json').write_bytes(encoded(summary))
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('archive', 'input-bundle', 'out'):
        p.add_argument('--'+arg, type=Path, required=True)
    p.add_argument('--refused-archive', type=Path, action='append', default=[])
    a = p.parse_args()
    run(a.archive.resolve(), a.input_bundle.resolve(), a.out.resolve(), a.refused_archive)
