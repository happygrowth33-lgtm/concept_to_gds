"""Byte-addressed schedules. HP addresses are offsets from aligned head/scratch bases."""
from dataclasses import dataclass
from math import ceil, isfinite

PORT_ROWS = 65536
ROWS = 4 * PORT_ROWS
CAP = 16384
LINE = 256
BASE_CLOCK = 125_000_000
SCRATCH_END = 90112


def geometry(row, plane):
    if not 0 <= row < ROWS:
        raise ValueError('token ID')
    p, r = divmod(row, PORT_ROWS)
    base = p * PORT_ROWS * 680
    if plane == 'plain':
        return p, base + r*680, 680
    if plane == 'high':
        return p, base + r*360, 360
    if plane == 'low':
        return p, base + PORT_ROWS*360 + r*320, 320
    raise ValueError('plane')


def lines(row, plane):
    _, addr, size = geometry(row, plane)
    return range(addr//LINE, (addr+size-1)//LINE+1)


def collect(ids, planes):
    """Two one-line caches per HP suffice for monotone survivors."""
    stats = [0]*4
    last = {}
    for row in ids:
        p = row // PORT_ROWS
        for plane in planes:
            for line in lines(row,plane):
                if line != last.get((p,plane)):
                    assert (line*LINE)//4096 == ((line+1)*LINE-1)//4096
                    stats[p] += 1
                    last[p,plane] = line
    return stats


def queue(ids):
    if len(ids) > CAP:
        return None
    if list(ids) != sorted(set(ids)):
        raise ValueError('IDs must be unique and ascending')
    sizes = [0]*4
    for row in ids:
        if not 0 <= row < ROWS:
            raise ValueError('invalid survivor')
        sizes[row//PORT_ROWS] += 1
    return sizes


def exact_reference(scores, upper):
    """Small directed test oracle for inclusive threshold, tie and fallback policies."""
    if len(scores) != len(upper) or not scores:
        raise ValueError('inconsistent arrays')
    if not all(map(isfinite,upper)):
        return 'fallback', None
    pivot = max(range(len(upper)),key=lambda i: (upper[i],-i))
    t = scores[pivot]
    if not isfinite(t):
        return 'fallback', None
    ids = [i for i,u in enumerate(upper) if u>=t]
    counts = queue(ids)
    if counts is None or any(not isfinite(scores[i]) for i in ids):
        return 'fallback', None
    return pivot,max(ids,key=lambda i: (scores[i],-i))


def record(rec, frozen):
    ids = rec['ids']
    counts = queue(ids)
    assert counts is not None and rec['pivot'] in ids and rec['winner'] in ids
    pivot = collect([rec['pivot']],('high','low'))
    gathers = collect(ids,('high','low'))
    # Frozen reference charges a DDR ID list. Our explicit queue is on chip.
    ref = [n*LINE + ceil(s*4/LINE)*LINE for n,s in zip(gathers,counts)]
    assert (sum(ref),max(ref),sum(counts),rec['winner']) == (
        frozen['pass2_bytes'], frozen['pass2_max_port_bytes'], frozen['survivors'], frozen['winner'])
    return dict(pivot_row=rec['pivot'],winner=rec['winner'],survivors=counts,pivot_ar=pivot,gather_ar=gathers)


@dataclass(frozen=True)
class Scenario:
    mhz: int
    gbps: float
    pass1_clks_per_row: float
    pass1_fixed: float = 0
    exact_clks: int = 52
    first_r: int = 24
    b_delay: int = 12

    @property
    def hz(self):
        return self.mhz*1e6

    @property
    def line_cycles(self):
        # Conservatively reserve an equal share of the aggregate bandwidth for
        # every HP even when survivors occupy just one. Never exceed bus speed.
        return max(16,ceil(LINE*self.hz/(self.gbps*1e9/4)))

    def head(self, rec):
        c = self.line_cycles
        t = self.first_r
        n = sum(rec['survivors'])
        # Stream the 43 beats of the activation on HP0. Three ARs, last 11 beats.
        # Round up each AR's time; price preprocessing as 1 activation/block/clk.
        stage = 3*t + 2*c + ceil(11*c/16) + 20
        # Each high reader has an 8-AR sequential window. A U line fills every
        # 64 rows. Double-buffer per producer; all four spill streams use HP0.
        # Charge the slower of service+write traffic and execution, plus drains.
        first = max(PORT_ROWS*self.pass1_clks_per_row+self.pass1_fixed,
                    (PORT_ROWS*360//LINE + ROWS*4//LINE)*c) + t + 4*(c+self.b_delay)
        pivot = 2 + max(rec['pivot_ar'])*(c+t) + self.exact_clks + 2
        # Process the four U quarters sequentially. 4 comparators, one 16-byte
        # beat/cycle. Block other intake while serializing matches to a shared
        # 16K*32-bit SRAM. 8 outstanding U reads, startup per quarter.
        scan = 4*t + ROWS*4//LINE*c + n
        # Drain each contiguous quarter slice through one shared read port, up
        # to one dispatched ID/clock; one separate 256B cache per plane/HP.
        # Within an HP serialize AR-to-last-R and exact kernels. Add n arbitration
        # clocks as a conservative shared-port bound; inter-HP work is concurrent.
        gather = n + max(b*(c+t)+s*self.exact_clks for b,s in zip(rec['gather_ar'],rec['survivors']))
        finish = 2 + 1 + self.b_delay + 2  # reduction, token W, B, retire
        return dict(stage=stage, pass1=first, pivot=pivot, u_scan_queue_write=scan,
                    queue_read_gather_exact=gather, finish=finish)

    def fallback(self, rec, cause):
        phases = self.head(rec)
        tail = phases.pop('finish')
        if cause == 'nonfinite_U':
            del phases['pivot'],phases['u_scan_queue_write'],phases['queue_read_gather_exact']
        elif cause == 'nonfinite_pivot':
            del phases['u_scan_queue_write'],phases['queue_read_gather_exact']
        elif cause == 'cap':
            # Drain the U read. Disable enqueue when observing match cap+1.
            phases['u_scan_queue_write'] += CAP+1-sum(rec['survivors'])
            del phases['queue_read_gather_exact']
        elif cause != 'nonfinite_gather':
            raise ValueError('unknown restart')
        # Deliberately use the serial gather path on all rows, four HPs in
        # parallel. Distinct lines amortize across adjacent rows in each plane.
        phases['fallback_exact'] = (PORT_ROWS*680//LINE*(self.first_r+self.line_cycles)
                                    + PORT_ROWS*self.exact_clks)
        phases['finish'] = tail
        return phases

    def embed_delta(self, token, old_lines):
        # Body and the mixed-plane op2 reader stay at 125 MHz, use HP0 absolute
        # addresses even when the token logically belongs to another quarter.
        new_lines = sum(len(lines(token,p)) for p in ('high','low'))
        old_expected = len(lines(token,'plain'))
        assert old_expected == old_lines
        base_line = max(16,ceil(LINE*BASE_CLOCK/(self.gbps*1e9/4)))
        clocks = 20 + max(0,new_lines-old_lines)*(base_line+self.first_r)
        return new_lines, clocks

def dma(rec, cause=None, *, fallback_numeric_fault=False):
    """Per-HP (AR, R beats, AW, W beats, strobed bytes) by ordered phase.

    Cap overflow is detected during the U readback; drain all remaining
    U reads for deterministic accounting. The late arithmetic fault case
    intentionally injects after the last exact survivor.
    """
    def vectors(ar=None, aw=None, r=None, w=None, wb=None):
        ar = ar or [0]*4
        aw = aw or [0]*4
        r = r or [16*i for i in ar]
        w = w or [16*i for i in aw]
        wb = wb or [16*i for i in w]
        return dict(ar=ar,r=r,aw=aw,w=w,wbytes=wb)
    a = dict(activation=vectors(ar=[3,0,0,0],r=[43,0,0,0]))
    if cause == 'plain':
        a['plain_weights'] = vectors(ar=[PORT_ROWS*680//LINE]*4)
    else:
        a['high_and_U_write'] = vectors(ar=[PORT_ROWS*360//LINE]*4,aw=[ROWS*4//LINE,0,0,0])
        if cause != 'nonfinite_U':
            a['pivot'] = vectors(ar=rec['pivot_ar'])
            if cause != 'nonfinite_pivot':
                a['U_read'] = vectors(ar=[PORT_ROWS*4//LINE]*4)
                if cause != 'cap':
                    a['gather'] = vectors(ar=rec['gather_ar'])
        if cause:
            if cause not in ('cap','nonfinite_U','nonfinite_pivot','nonfinite_gather'):
                raise ValueError('unknown restart')
            # Keep the already loaded activation. Interleave the two monotone
            # streams per quarter, caching one current 256-byte line per plane.
            a['fallback_high'] = vectors(ar=[PORT_ROWS*360//LINE]*4)
            a['fallback_low'] = vectors(ar=[PORT_ROWS*320//LINE]*4)
    if fallback_numeric_fault:
        if not cause or cause == 'plain':
            raise ValueError('expected restarted exact pass')
    else:
        a['finite_winner'] = vectors(aw=[1,0,0,0],w=[1,0,0,0],wb=[4,0,0,0])
    return a


def test():
    # Boundary tests, including an inclusive tie across ports.
    assert exact_reference([5,5,1],[5,6,1]) == (1,0)
    assert exact_reference([1,3,3],[4,4,3]) == (0,1)
    assert exact_reference([1]*CAP,[1]*CAP) == (0,0)
    assert exact_reference([1]*(CAP+1),[1]*(CAP+1)) == ('fallback',None)
    for f,u in [([1],[float('inf')]),([float('nan')],[1]),([2,float('-inf')],[3,2])]:
        assert exact_reference(f,u) == ('fallback',None)
    assert collect([0,PORT_ROWS-1,PORT_ROWS,ROWS-1],('high','low')) == [8,4,0,4]
    assert geometry(ROWS-1,'low')[1] + 320 == ROWS*680
    for p in range(4):
        for plane in ('plain','high','low'):
            addrs = [geometry(p*PORT_ROWS+i,plane)[1:] for i in (0,PORT_ROWS-1)]
            assert addrs[0][0] % 4096 == 0
            assert (sum(addrs[-1])) % 4096 == 0
    dummy = dict(pivot_ar=[4,0,0,0],gather_ar=[6,4,0,0])
    assert 'finite_winner' not in dma(dummy,'nonfinite_pivot',fallback_numeric_fault=True)
    for fault,last in [('nonfinite_U','high_and_U_write'),('nonfinite_pivot','pivot'),
                       ('cap','U_read'),('nonfinite_gather','gather')]:
        phases = dma(dummy,fault)
        assert list(phases)[-4] == last
        assert sum(phases['fallback_high']['r']+phases['fallback_low']['r'])*16 == ROWS*680
