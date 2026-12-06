"""Independently check the numerical review against the archived geometry and two RTL cases."""
import csv
import hashlib
import json
import math
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
REVIEW = HERE.parent
BASE = REVIEW.parent

def main():
    usage = json.loads((HERE / 'usage.json').read_text())
    records = usage['records']
    assert len(records) == len({r['session_sha256'] for r in records}) == 6
    assert {r['provider'] for r in records} == {'Claude', 'Antigravity'}
    assert len({(r['provider'], r['phase']) for r in records}) == 6
    for r in records:
        assert (HERE / r['curated_response']).is_file()
        assert r['known_tokens'] == sum(r['usage'][key] for key in r['additive_components'])
    assert sum(r['known_tokens'] for r in records) == usage['known_engineering_tokens']
    assert sum(Decimal(str(r['provider_reported_usd'])) for r in records if r['provider_reported_usd'] is not None) == Decimal(usage['reported_list_usd_claude'])
    projection_path = BASE / 'projections/parallel-results.json'
    product_path = BASE / 'product-rate/comparison.json'
    model = json.loads((REVIEW / 'roofline-results.json').read_text())
    for key, path in [('projection', projection_path), ('product', product_path)]:
        assert hashlib.sha256(path.read_bytes()).hexdigest() == model['source_sha256'][key]
    trace = json.loads(projection_path.read_text())
    by_stall = {r['stall']: r for r in trace if r['group']=='ffn' and r['ports']==4}
    assert len(by_stall)==2 and all(r['fixed_mismatches']==0 for r in by_stall.values())
    streams = {'ideal_source': by_stall[False], 'seeded_stalls': by_stall[True]}
    result = json.loads((BASE/'projections/results.json').read_text())
    width, hidden = result['tensors']['gate']['dims']
    assert result['tensors']['up']['dims'] == [width,hidden] == [640,2048]
    layers=18
    mac=width*hidden*layers*3
    weights=Fraction(mac*34,32)
    assert weights==75202560 and mac==70778880
    assert Fraction(10_000_000_000,1)/(4*16*Fraction(4,5))==195312500
    assert weights/Fraction(6_400_000)==Fraction('11.7504')
    assert weights/Fraction(10_000_000)==Fraction('7.520256')
    with (REVIEW/'roofline-matrix.csv').open() as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==model['scenario_count']==180
    for row in rows:
        sample=streams[row['source']]
        gates=row['scope']=='gate_up'
        n=int(row['tokens'])
        expected_macs=n*width*hidden*layers*(2 if gates else 3)
        expected_weights=Fraction(expected_macs*34,n*32)
        edge=(sample['input_bytes']-sample['weight_bytes']+sample['dense_output_bytes'] if gates else 2*width*4)*layers
        # Finite packet protocol has the same byte count under either stall pattern.
        assert int(row['boundary_bytes'])==expected_weights+n*edge and int(row['MAC'])==expected_macs
        period_ns=1000/int(row['MHz'])
        source_bytes_per_ns=sample['input_bytes']/sample['cycles']/period_ns
        service=min(source_bytes_per_ns,float(row['DDR_GB_s']))
        transfer_ms=int(row['boundary_bytes'])/service/1e6
        mac_per_ns=sample['rows']*width/sample['cycles']/period_ns
        expected_ms=max(transfer_ms,expected_macs/mac_per_ns/1e6)
        assert math.isclose(expected_ms,float(row['overlapped_floor_ms']),rel_tol=1e-12)
    print('PASS: six metered provider calls, source hashes, two RTL traces, 180 transfer and compute bounds, and the common 80% case')

if __name__=='__main__':
    main()
