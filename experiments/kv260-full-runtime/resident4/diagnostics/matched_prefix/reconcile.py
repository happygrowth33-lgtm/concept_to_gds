"""Independently reaggregate the terminal short16 trace, directly from accepted port beats and retirements."""
import argparse
import csv
import gzip
import hashlib
import io
import json
from collections import Counter
from pathlib import Path

PINS = {"full.csv": "f81a043915ea7710825f0713e4d53942e5ef1e9e78c12d20080a7148d877040e",
        "axi.csv": "22841f38cf1230dc3ab37050a46414bac7ca946590fdbf5f68c33cd7914dfe3e",
        "position-timing.csv": "6a730563f94dd5ab17925e8e4ecc7302e5b8cb84a7093d2fa11afa6e2436c32f"}


def read(folder, name):
    p = folder / name
    raw = p.read_bytes() if p.is_file() else gzip.decompress((folder / (name+".gz")).read_bytes())
    if hashlib.sha256(raw).hexdigest() != PINS[name]:
        raise ValueError("trace hash: "+name)
    return io.StringIO(raw.decode())


def reconcile(folder):
    commands, service, ports, counts = {}, {4:Counter(), 5:Counter()}, {}, Counter()
    for row in csv.reader(read(folder, "full.csv")):
        if row[0] == "retire":
            pos, pc, op = map(int, row[1:4])
            if pos in service and pc:
                if (pos, pc) in commands:
                    raise ValueError("duplicate retirement")
                commands[pos, pc] = list(map(int, row[6:11]))
                if pc <= 542:
                    service[pos][op] += int(row[10])
    for pos, last in ((4,542), (5,545)):
        if [pc for p, pc in commands if p == pos] != list(range(1,last+1)):
            raise ValueError("retirement sequence")
    for row in csv.DictReader(read(folder, "axi.csv")):
        pos, pc, hp = (int(row[k]) for k in ("position","pc","hp"))
        if pos == 5 and pc in (543,544,545):
            if (pc,hp) in ports:
                raise ValueError("duplicate port")
            ports[pc,hp] = Counter({n:int(row[n]) for n in ("ar","r","aw","w","b","wbytes")})
    by_pc = {}
    for pc in (543,544,545):
        bus = sum((ports[pc,h] for h in range(4)),Counter())
        rb, wb, ar, b, cycles = commands[5,pc]
        if [bus["r"]*16,bus["wbytes"],bus["ar"],bus["aw"],bus["b"]] != [rb,wb,ar,b,b]:
            raise ValueError("port versus retire mismatch")
        by_pc[pc] = dict(read_bytes=rb,wstrb_bytes=wb,ar=ar,aw=bus["aw"],w_beats=bus["w"],b=b,
                         issue_to_retire_clocks=cycles)
        counts.update(by_pc[pc])
    windows = {}
    inputs, first_gather_result = [], None
    for row in csv.DictReader(read(folder, "position-timing.csv")):
        pos = int(row["position"])
        windows[pos] = int(row["end_cycle"])-int(row["start_cycle"])
        if pos <= 5:
            inputs.append(int(row["input_id"]))
        if pos == 5 and row["gather"] == "1":
            first_gather_result = int(row["mmio_result"])
    counts = dict(counts)
    growth = sum(service[5].values())-sum(service[4].values())
    tail = counts["issue_to_retire_clocks"]
    adjacent = windows[5]-windows[4]
    return dict(source="terminal 6-input/16-output short16; earliest R/B 24/12", raw_sha256=PINS,
                short_prefix_ids=inputs, short_first_gather_mmio_result=first_gather_result, tail_by_pc=by_pc, tail_total=counts, gqa_common_growth=service[5][11]-service[4][11],
                common_PC_1_to_542_growth=growth, adjacent_mmio_growth=adjacent,
                adjacent_mmio_residue_growth=adjacent-growth-tail,
                adjacent_minus_previous_slope_minus_tail=adjacent-(windows[4]-windows[3])-tail,
                conditional_same_common_service_extra_busy_clocks=tail+2*len(by_pc),
                conditional_assumption="Each of the three additional descriptors adds one FETCH and one accepted ISSUE clock. Common service and control must match.",
                observed_same_position_pairs=0, observed_csr_0x50=None, observed_board_times=None)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    print(json.dumps(reconcile(p.parse_args().archive),indent=2))
