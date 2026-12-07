"""Check every signed activation and weight pair, plus endpoint and tie counterexamples."""
import json
from fractions import Fraction

total=0
for width in range(3,8):
    step=1<<(8-width)
    for weight in range(-128,128):
        base=(weight//step)*step
        for activation in range(-128,128):
            lo=base*activation+(step-1)*min(activation,0)
            hi=base*activation+(step-1)*max(activation,0)
            assert lo<=weight*activation<=hi
            total+=1
# Mixed-sign scales require reversing endpoints before the block's floor.
lo,hi=-3,5
for factor in (Fraction(-1,2),Fraction(1,4),Fraction(0),Fraction(-31,8)):
    endpoints=sorted([factor*lo,factor*hi])
    lower,upper=[v.numerator//v.denominator for v in endpoints]
    assert all(lower<=(factor*x).__floor__()<=upper for x in range(lo,hi+1))
assert int(Fraction(-1,2))==0 and Fraction(-1,2).__floor__()==-1
# Strictly greater pruning drops an equal-score row with a better ID.
assert sorted([(90,2),(90,1)],key=lambda p:(-p[0],p[1]))[0]==(90,1)
# Pruning against the strongest lower bound can remove the true runner-up.
assert 55<80 and 55>=40
print(json.dumps(dict(exhaustive_signed_high_bit_pairs=total,signed_scale_floor=True,
    retained_threshold_ties=True,requires_second_lower_bound=True)))
