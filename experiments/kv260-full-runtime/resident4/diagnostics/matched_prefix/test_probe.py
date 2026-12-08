"""Exercise the selected runtime's packing, validation and QUIET path without a device."""
import copy
import json
from pathlib import Path
import struct
import subprocess
import unittest

import launch
import probe

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parents[1]
RT = probe.load("gd4_runtime_test", PACKAGE/"runtime.py")
CLOCK = dict(name="decoder_clk", period_ns=8, frequency_mhz=125, bd_hz=125000000)
REF = dict(name="pl0_ref", period_ns=10, bd_hz=100000000)
RATE = 100000000


class SimulatedIoctl:
    """Only the Linux syscall is substituted. The production Python backend constructs and decodes each buffer."""
    def __init__(self, output):
        self.output = output
        self.status = 0
        self.next_pos = None

    def __call__(self, fd, code, data, mutate):
        assert mutate and fd == 10
        index = (code & 255) - RT.LINUX["ioctl_first"]
        if index == 4:
            data[:] = struct.pack("<4I",self.status,3,0,1)
            return
        if index == 2:
            self.epoch, zero = struct.unpack_from("<2I", data)
            assert zero == 0
            self.next_pos = 0
            self.status, gather, count, pc = 18, 0, 1, 0
        else:
            epoch, _, position, gather = struct.unpack_from("<4I", data)
            assert index == 3 and epoch == self.epoch and position == self.next_pos
            self.next_pos += 1
            self.status, count = (10, 545) if gather else (2, 542)
            pc = count
        data[-32:] = struct.pack("<8I",self.status,gather,self.output if gather else 0,count,count,0,4+gather,pc)


def pair(name, first):
    ids, output = probe.REQUESTS[name]
    entry = dict(name=name,block=0,order=[first,not first],epochs=[40,41])
    cls = probe.observe(RT.PhysicalBackend)
    engine = object.__new__(cls)
    engine.fd, engine.ioctl = 10, SimulatedIoctl(output)
    events = []
    for epoch, treatment in zip(entry["epochs"],entry["order"],strict=True):
        events.append(dict(start_epoch=epoch,pl0_hz=RATE))
        events.append(probe.capture(engine, epoch, None, None, False))
        for pos, token in enumerate(ids):
            events.append(probe.capture(engine, epoch, pos, token, treatment and pos==len(ids)-1))
        events.append(dict(end_epoch=epoch,pl0_hz=RATE))
    return events, entry


class TestProbe(unittest.TestCase):
    def test_actual_runtime_inputs_and_fences(self):
        for name in probe.REQUESTS:
            for order in (False,True):
                events, entry = pair(name,order)
                result = probe.score(events,entry,RATE,8)
                self.assertEqual(result["target_gather_minus_nongather"]["C"],1)
                self.assertEqual(result["target_gather_minus_nongather"]["busy_ns"],8)
                self.assertTrue(all(r["C"]==0 for r in result["earlier_TOKEN_differences"]))
                delta = result["target_gather_minus_nongather"]
                self.assertEqual(delta["outside_busy_ns"],delta["W_ns"]-8)

    def test_scoring_refusals(self):
        events, entry = pair("short",False)
        mutations = [(2,"args",[40,3,0,0]), (3,"args",[40,818,99,0]), (2,"quiet",[2,1,0,1]),
                     (1,"args",[41,0]), (-2,"returned",1), (-2,"end_ns",events[-2]["start_ns"]+(1<<32)*8),
                     (-2,"end_ns",events[-2]["start_ns"]+1), (-1,"pl0_hz",0),
                     (-2,"receipt",[10,1,9079,545,545,1,5,545])]
        for idx,key,bad in mutations:
            with self.subTest(idx=idx,key=key):
                rows = copy.deepcopy(events)
                rows[idx][key] = bad
                with self.assertRaises(ValueError):
                    probe.score(rows,entry,RATE,8)
        with self.assertRaises(ValueError):
            probe.score(events[:-1],entry,RATE,8)

    def test_clock(self):
        self.assertEqual(probe.period_ns(CLOCK,REF,RATE),8)
        for rate in (0,float("nan"),-5,200000000,True,None):
            with self.assertRaises(ValueError):
                probe.period_ns(CLOCK,REF,rate)
        for key, val in (("period_ns",float("nan")),("frequency_mhz",0),("bd_hz",100000000)):
            with self.assertRaises(ValueError):
                probe.period_ns(CLOCK|{key:val},REF,RATE)

    def test_schedule_and_wrap(self):
        entries = probe.plan(41003,65520)
        self.assertEqual(entries,probe.plan(41003,65520))
        self.assertEqual([e for row in entries for e in row["epochs"]], list(range(65520,65536)))
        for name in probe.REQUESTS:
            self.assertEqual(sum(r["order"][0] for r in entries if r["name"]==name),2)
        for first in (65521,65536,-1,0):
            with self.assertRaises(ValueError):
                probe.plan(41003,first)

    def test_wrapper(self):
        original = (PACKAGE/"board/deploy.sh").read_bytes()
        script = launch.wrapper(original, Path("/opt/test only/probe.py"), Path("/var/tmp/cohort"))
        subprocess.run(["/bin/bash","-n"],input=script,text=True,check=True)
        self.assertNotIn("trial.py measure",script)
        self.assertEqual(script.count(" --lease-fd 9 8>&-"),1)
        self.assertLess(script.index("--admit-only"),script.index("\ntrap restore EXIT"))
        self.assertLess(script.index("\ntrap restore EXIT"),script.index("\nxmutil loadapp"))
        with self.assertRaises(ValueError):
            launch.wrapper(original+b"\n",Path("p"),Path("c"))

    def test_r41_trace_contract(self):
        audit = json.loads((HERE/"trace-reconciliation.json").read_bytes())
        self.assertEqual(audit["short_prefix_ids"],probe.REQUESTS["short"][0])
        self.assertEqual(audit["short_first_gather_mmio_result"],probe.REQUESTS["short"][1])
        self.assertEqual(audit["tail_total"],dict(read_bytes=178266288,wstrb_bytes=3252,ar=696353,aw=204,
                                                  w_beats=204,b=204,issue_to_retire_clocks=3158235))
        self.assertEqual((audit["gqa_common_growth"],audit["common_PC_1_to_542_growth"]),(10962,10959))
        self.assertEqual(audit["observed_same_position_pairs"],0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
