"""Verify one-token CPU prefill profile against the frozen full application oracle."""
import argparse
import json
from pathlib import Path
from check import check_reference, read
from check_cpu import profile, check

def verify(base):
    oracle=check_reference()
    report={}
    for name in ('short','storage'):
        expected=oracle[name]
        timings={}
        for mode in ('on','off'):
            r=read(base/f'{name}-{mode}.json')
            check(r['threads']==4 and r['prompt_ids']==expected['prompt_ids'] and
                  r['output_ids']==expected['output_ids'][:1] and not r['eog'] and
                  expected['delivered_hex'].startswith(r['delivered_hex']), 'first-token oracle')
            timings[mode]=1000*r['prefill_s']
        measured=profile(base/f'{name}.txt.gz',len(expected['prompt_ids']),decode_steps=0)
        gates=measured['layer0_gate_plus_up_envelope_ns']['prefill']
        op=read(base/f'{name}-summary.json')
        ref=sum(g['wall_ns'] for g in op['per_layer'] if g['phase']=='prefill' and
                g['weight'] in ('blk.0.ffn_gate.weight','blk.0.ffn_up.weight'))
        check(gates==ref, 'independent aggregate vs operator result')
        report[name]={'input_positions':len(expected['prompt_ids']),'outputs':1,
                      'observed_layer0_gate_plus_up_ms':gates/1e6,
                      'observed_all_54_prefill_op_envelopes_ms':measured['sum_op_envelopes_ns']['prefill']/1e6,
                      'application_prefill_ms_profile_on_off':timings,'four_worker_events':measured['events']}
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    print(json.dumps(verify(parser.parse_args().folder),indent=2))
