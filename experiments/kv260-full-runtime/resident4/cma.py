"""Derive the contiguous-memory requirement of the four-port package and compare it with board evidence.

Requirement: every arena is one dma_alloc_coherent() of PAGE_ALIGN(bytes) in a 31-bit identity
window, all seven held at once. The measured side is quoted from the board owner's committed
residency probes; this script reads them from Git so the numbers cannot drift.
"""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from runtime import ARENAS, GEOMETRY, PROFILE

HERE = Path(__file__).resolve().parent
PAGE = 4096                     # arm64 4 KiB granule on 5.15.0-1070-xilinx-zynqmp; the probes assert the same
EVIDENCE_COMMIT = '7f903849'    # experiment/kv260-dma-evolution-board
EVIDENCE_DIR = 'systems/ssd_npu/gemma_bulk/dma_evolution/board/evidence/residency/'
EVIDENCE = {'preflight.txt': '0597cb428eb1258f446cc33b5bf59ac8ed7739b0607422989fbac7e52b23eeeb',
            'physical.log': '418337fc5f2ea4382c7af7f0f32916647189954a8ff8ef94d40eb9a4dacfffb1',
            'cma72-receipt.txt': '0a6de387d5f4d1146713e9703ab8e85cf6285f456808b0ac31e98bc73873a634'}
LEGACY_ARENA7 = PROFILE['refused_legacy']['arena7_bytes']


def page_align(n):
    return (n+PAGE-1)//PAGE*PAGE


def requirement():
    rows = [{'id': a['id'], 'name': a['name'], 'bytes': a['bytes'], 'page_rounded': page_align(a['bytes']),
             'pages': page_align(a['bytes'])//PAGE, 'slack': page_align(a['bytes'])-a['bytes']} for a in ARENAS]
    order = sorted(rows, key=lambda r: -r['page_rounded'])
    total = sum(r['page_rounded'] for r in rows)
    legacy = total-page_align(ARENAS[6]['bytes'])+page_align(LEGACY_ARENA7)
    return {'page_bytes': PAGE, 'arenas': rows, 'logical_bytes': sum(r['bytes'] for r in rows),
            'page_rounded_bytes': total, 'page_rounded_mib': round(total/2**20, 3),
            'largest_contiguous': {'arena': order[0]['name'], 'bytes': order[0]['page_rounded'],
                                   'mib': order[0]['page_rounded']/2**20},
            'contiguous_runs_over_100_mib': [r['name'] for r in order if r['page_rounded'] > 100 << 20],
            'reserve_order': [r['name'] for r in order],
            'hp2_package_page_rounded_bytes': legacy, 'saved_against_hp2_package': legacy-total}


def measured(repository):
    def text(name):
        raw = subprocess.check_output(['git', 'show', f'{EVIDENCE_COMMIT}:{EVIDENCE_DIR}{name}'], cwd=repository)
        if hashlib.sha256(raw).hexdigest() != EVIDENCE[name]:
            raise ValueError('board evidence changed: '+name)
        return raw.decode()
    pre, log = text('preflight.txt'), text('physical.log')
    shards = re.search(r'accepted=(\d+) requested=(\d+) concurrent_bytes=(\d+) touched_and_checked=1 all_held=1',
                       text('cma72-receipt.txt'))
    assert shards[1] == shards[2]

    def kib(source, pattern):
        return int(re.search(pattern+r'\s+(\d+) kB', source)[1])*1024
    regions = [int(m[1]) for m in re.finditer(r'allocate role=\S+ bytes=(\d+) \S+ success=1', log)]
    plan = re.search(r'plan regions=(\d+) allocated=(\d+) concurrent_bytes=(\d+)', log)
    assert int(plan[1]) == int(plan[2]) == len(regions) and int(plan[3]) == sum(regions)
    return {'source': f'{EVIDENCE_COMMIT}:{EVIDENCE_DIR}', 'files_sha256': EVIDENCE,
            'kernel': re.search(r'^\S+xilinx-zynqmp$', pre, re.M)[0], 'image': 'k26-starter-kits.bit.bin',
            'method': 'userspace DMA_HEAP_IOCTL_ALLOC on /dev/dma_heap/reserved, every page touched, all held at once',
            'cma_total_bytes': kib(pre, 'CmaTotal:'), 'cma_free_at_preflight_bytes': kib(pre, 'CmaFree:'),
            'cma_free_before_probe_bytes': kib(log, 'memory before CmaFree:'),
            'cma_free_all_held_bytes': kib(log, 'memory all_held CmaFree:'),
            'cma_free_after_release_bytes': kib(log, 'memory released CmaFree:'),
            'concurrent_bytes_held': max(sum(regions), int(shards[3])),
            'probes': [{'regions': len(regions), 'concurrent_bytes': sum(regions)},
                       {'regions': int(shards[1]), 'concurrent_bytes': int(shards[3])}],
            'largest_contiguous_bytes': max(regions), 'second_largest_contiguous_bytes': sorted(regions)[-2],
            'physical_addresses_recorded': False, 'allocated_through_the_device_dma_mask': False}


def verdict(need, have):
    over_100 = len(need['contiguous_runs_over_100_mib'])
    checks = {
        'pool_size_admits_total': need['page_rounded_bytes'] <= have['cma_total_bytes'],
        'largest_run_was_demonstrated': need['largest_contiguous']['bytes'] <= have['largest_contiguous_bytes'],
        'total_concurrent_was_demonstrated': need['page_rounded_bytes'] <= have['concurrent_bytes_held'],
        'three_runs_over_100_mib_were_demonstrated': over_100 <= 1 or
        have['second_largest_contiguous_bytes'] >= sorted(r['page_rounded'] for r in need['arenas'])[-2],
        'addresses_below_2_gib_were_demonstrated': have['physical_addresses_recorded'],
        'kernel_dma_alloc_coherent_path_was_demonstrated': have['allocated_through_the_device_dma_mask'],
    }
    return {'checks': checks, 'existing_physical_evidence_suffices': all(checks.values()),
            'shortfall_against_demonstrated_concurrent_bytes':
                max(0, need['page_rounded_bytes']-have['concurrent_bytes_held']),
            'share_of_cma_pool': round(need['page_rounded_bytes']/have['cma_total_bytes'], 4),
            'needed_next': 'run cma_plan_probe on the board (coordinator, root): the exact seven runs, largest first, '
                           'all held, with physical frame numbers checked below 2 GiB; then the driver itself on a '
                           'released image, which is the only test of the 31-bit dma_alloc_coherent path'}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repository', type=Path, default=HERE)
    a = p.parse_args()
    need, have = requirement(), measured(a.repository)
    print(json.dumps({'package': PROFILE['package'], 'geometry_sha256': GEOMETRY, 'derived_requirement': need,
                      'measured_on_board': have, 'assessment': verdict(need, have)}, indent=2))
