"""Validate the public dispatch and cut logs using the archived scalar descriptor table."""
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
DECK = HERE.parent / "resident-ffn4-rope/replay/expected.tsv"
HASHES = ["dafd86231883fb1ad858f11caa2adcb261dd2ddd31c453eb9b051a046a3f2d40",
          "fd799df5f188b192c0aa5774f531629312c7866839c0a746966c01b9b28bb8d2"]


def commands():
    assert hashlib.sha256(DECK.read_bytes()).hexdigest() == "1af85cc6e04cf50eed06d50121afc1edfaf92a982e343a7523deebf9066c8441"
    ops = {pc: op for line in DECK.read_text().splitlines()
           for pos,pc,op,*_ in [list(map(int,line.split()))] if pos == 5}
    assert set(ops) == set(range(1,546))
    yield (0,0,0,1,9)
    pc = 1
    while pc <= 545:
        op = ops[pc]
        positions = (0,1) if pc <= 542 else (1,)
        if op == 10:
            assert ops[pc+1] == 11
            for position in positions:
                yield (position,pc,0,10,9)
                yield (position,pc+1,0,11,9)
            pc += 2
            continue
        if op in (16,17) and len(positions) == 2:
            yield (0,pc,1,op,9)
        else:
            for position in positions:
                yield (position,pc,0,op,9)
        pc += 1
    for pc in range(1,546):
        yield (2,pc,0,ops[pc],9)


def main():
    expected = list(commands())
    assert len(expected) == 1543 and sum(r[2] for r in expected) == 90
    for mode in (0,1):
        path = HERE / f"mode{mode}.log"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == HASHES[mode]
        rows = {"CMD": [], "CUT": [], "DONE": []}
        for line in path.read_text().splitlines():
            name, *fields = line.split()
            rows[name].append(tuple(map(int, fields)))
        assert rows["CMD"] == expected
        assert rows["DONE"] == [(1633,1633,0)]
        cuts = rows["CUT"]
        assert [r[0] for r in cuts] == [5,6,7,25,30]
        cycles = [(15959,4127,4127,14093,81440), (17130,4478,4517,16430,90837)]
        assert tuple(r[1] for r in cuts) == cycles[mode]
        assert [r[2] for r in cuts] == [697696,175456,175456,698496,4179296]
        assert [r[4] for r in cuts] == [32,8,8,20,20]
        assert [r[5] for r in cuts] == [2048,512,512,1280,1280]
        assert all(r[3] == r[5]*4 for r in cuts) and sum(r[5] for r in cuts) == 5632
    print("PASS two 1,543-dispatch traces, 90 shared groups, same epoch, five measured layer-0 cuts")


if __name__ == "__main__":
    main()
