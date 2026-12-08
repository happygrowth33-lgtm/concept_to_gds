"""Independently replay the frozen decode demand stream; check physical behavior and matched command costs."""
import argparse
import csv
import json
from collections import Counter, defaultdict, deque
from pathlib import Path

LOCAL = {1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12}


def require(value, message):
    if not value:
        raise ValueError(message)


class Buffer:
    def __init__(self, arenas, policy):
        self.arenas = arenas
        self.policy = policy
        self.slots = [None, None]
        self.victim = 0
        self.counts = Counter()

    def drop(self, i):
        if self.slots[i] is not None:
            _, consumed = self.slots[i]
            self.counts["unused_fill_bytes"] += 16 * (16 - len(consumed))
            self.slots[i] = None

    def apply(self, event, addr):
        line = addr & ~255
        beat = (addr - line) // 16
        if event == "T":
            for i in range(2):
                self.drop(i)
            return
        if event == "w":
            for i, slot in enumerate(self.slots):
                if slot is not None and (self.policy == "all_writes" or slot[0] == line):
                    self.drop(i)
            return "W", addr, 1
        self.counts["demand_read_bytes"] += 16
        for i, slot in enumerate(self.slots):
            if slot is not None and slot[0] == line:
                if self.policy == "read_lru":
                    self.victim = 1-i
                slot[1].add(beat)
                self.counts["hits"] += 1
                return
        self.counts["ar"] += 1
        if not any(base <= line and line+256 <= end for base, end in self.arenas):
            self.counts["single_reads"] += 1
            self.counts["physical_read_bytes"] += 16
            return "R", addr, 1
        self.counts["fills"] += 1
        self.counts["physical_read_bytes"] += 256
        i = self.slots.index(None) if None in self.slots else self.victim
        self.drop(i)
        self.slots[i] = (line, {beat})
        self.victim = 1-i
        return "R", line, 16


def replay(source, arenas, baseline):
    cache = Buffer(arenas, "matching_writes")
    flush = Buffer(arenas, "all_writes")
    lru = Buffer(arenas, "read_lru")
    policy_ar = defaultdict(Counter)
    actual = deque()
    demands = []
    for row in csv.DictReader((source/"decode-local.csv").open()):
        pc,op,addr,n = map(int,(row["pc"],row["op"],row["address"],row["beats"]))
        ev = row["event"]
        if ev in ("r","w","T"):
            require(not actual, f"Missing predicted physical transfer before {row}")
            demands.append((pc,op,ev,addr,n))
            flush_transfer = flush.apply(ev,addr)
            lru_transfer = lru.apply(ev,addr)
            predicted = cache.apply(ev,addr)
            if ev=="r":
                for name, transfer in (("matching_write",predicted),("all_writes",flush_transfer),("read_lru",lru_transfer)):
                    policy_ar[name][op] += int(transfer is not None)
            if baseline:
                predicted = None if ev=="T" else (ev.upper(),addr,1)
            if predicted:
                actual.append(predicted)
        else:
            require(actual and actual.popleft()==(ev,addr,n), f"Physical address/length differs {row}")
    require(not actual and demands[-1][2]=="T", "Incomplete trace")
    return demands, {"matching_write":dict(cache.counts),"all_writes":dict(flush.counts),
                     "read_lru":dict(lru.counts),"ar_by_opcode":dict(policy_ar)}


def command_rows(run):
    with (run/"full.csv").open() as f:
        return [tuple(map(int,row[1:])) for row in csv.reader(f) if row[0]=="retire"]


def compare(base, candidate):
    a, b = command_rows(base), command_rows(candidate)
    require(len(a)==len(b)==3801, "Incorrect retirement count")
    counts = defaultdict(Counter)
    for x,y in zip(a,b):
        require(x[:5]==y[:5] and x[6]==y[6] and x[8]==y[8], f"Descriptor/write drift {x[:3]}")
        pos, _, op, logical, _, physical, _, ar, _, cycles = y
        if op not in LOCAL:
            require(x[5:9]==y[5:9], f"Foreign traffic drift {x[:3]}")
        phase = "decode" if pos==6 else "prefill"
        for name in ("all", f"op{op}", "local" if op in LOCAL else "external"):
            counts[phase,name].update(dict(commands=1,logical_bytes=logical,
                                    physical_base=x[5],physical_candidate=physical,
                                    ar_base=x[7],ar_candidate=ar,
                                    cycles_base=x[-1],cycles_candidate=cycles))
    result={}
    for key, c in counts.items():
        out = dict(c)
        for mode in ("base","candidate"):
            cycles = c["cycles_"+mode]
            out["logical_read_B_per_clock_"+mode] = c["logical_bytes"]/cycles
            out["physical_read_B_per_clock_"+mode] = c["physical_"+mode]/cycles
        out["cycle_delta"] = c["cycles_candidate"]-c["cycles_base"]
        result["/".join(key)] = out
    return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument("fixture",type=Path)
    p.add_argument("base",type=Path)
    p.add_argument("candidate",type=Path)
    a=p.parse_args()
    rows=list(csv.reader((a.fixture/"arenas.tsv").open(),delimiter="\t"))
    arenas=[(int(b),int(b)+int(n)) for _,b,n,_ in rows[1:6]]
    bd,bm=replay(a.base,arenas,True)
    cd,cm=replay(a.candidate,arenas,False)
    require(bd==cd and bm==cm,"Baseline and candidate logical demand sequences differ")
    print(json.dumps({"decode_model":cm,"matched":compare(a.base,a.candidate)},indent=2))


if __name__=="__main__":
    main()
