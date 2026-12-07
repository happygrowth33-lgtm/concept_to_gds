"""KV260 host and firmware checks, also used by the deployment guard before programming."""
import json
import os
import re
import time
from pathlib import Path

PROC = Path("/proc")
SYS = Path("/sys")


def require(value, message):
    if not value:
        raise ValueError(message)


def maintenance(argv):
    names = {Path(x).name for x in argv[:2]}
    if any(n.startswith("unattended-upgrade-shutdown") for n in names):
        return False
    return bool(names & {"apt", "apt-get", "apt.systemd.daily", "dpkg", "unattended-upgrade",
                         "unattended-upgrades", "packagekitd-refresh"}) or any(n.startswith("dpkg-") for n in names)


class WindowDrift(ValueError):
    pass


def window(ok, message):
    if not ok:
        raise WindowDrift(message)


def active_maintenance():
    active = []
    for p in PROC.glob("[0-9]*/cmdline"):
        try:
            args = [os.fsdecode(b) for b in p.read_bytes().split(b"\0") if b]
            if maintenance(args):
                active.append(args[:2])
        except (FileNotFoundError, ProcessLookupError):
            pass
    return active


def cpu():
    values = []
    for line in (PROC / "stat").read_text().splitlines():
        name, *fields = line.split()
        if name in ("cpu0", "cpu1", "cpu2"):
            ticks = list(map(int, fields[:8]))
            values.append((sum(ticks), sum(ticks[3:5])))
    require(len(values) == 3, "CPU accounting unavailable")
    return values


def child_window(pid):
    values = cpu()
    # Process /stat aggregates user and system ticks for all live threads.
    try:
        fields = (PROC / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
    except FileNotFoundError:
        return None
    return values, sum(int(fields[i]) for i in (11,12)), time.monotonic()


def external_busy(before, after):
    first, work0, t0 = before
    last, work1, t1 = after
    busy_ticks = sum((t-i) - (u-j) for (u,j),(t,i) in zip(first,last))
    return max(0., (busy_ticks - (work1-work0)) / os.sysconf("SC_CLK_TCK") / (t1-t0))


def quiet():
    before = cpu()
    time.sleep(0.8)
    after = cpu()
    busy = [1 - (i1-i0)/(t1-t0) for (t0,i0),(t1,i1) in zip(before, after)]
    window(sum(busy) <= .15 and max(busy) <= .15, f"benchmark CPUs occupied: {busy}")
    return {"busy_fraction": busy, **state()}


def wait_quiet(limit=60):
    deadline = time.monotonic() + limit
    while True:
        try:
            return quiet()
        except WindowDrift:
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)


def state():
    window(not active_maintenance(), "package maintenance active")
    rates = []
    for n in range(3):
        d = SYS / f"devices/system/cpu/cpu{n}/cpufreq"
        rates.append([(d / k).read_text().strip() for k in ("scaling_governor","scaling_cur_freq")])
    window(rates == [["userspace", "1333333"]] * 3, f"CPU clock drift: {rates}")
    temps = {p.parent.name: int(p.read_text()) for p in SYS.glob("class/thermal/thermal_zone*/temp")}
    window(temps and max(temps.values()) < 80000, f"thermal measurement window rejected: {temps}")
    cooling = {p.parent.name: int(p.read_text()) for p in SYS.glob("class/thermal/cooling_device*/cur_state")}
    # Regulators and fan cooling devices can be active without CPU throttling.
    for name, level in cooling.items():
        typ = (SYS / "class/thermal" / name / "type").read_text().strip().lower()
        window(not ("cpufreq" in typ and level > 0), f"CPU throttled: {name}")
    return {"kernel": os.uname().release, "boot": (PROC/"sys/kernel/random/boot_id").read_text().strip(),
            "board": (PROC/"device-tree/model").read_bytes().rstrip(b"\0").decode(),
            "governor_freq_khz": rates, "temp_mC": temps, "cooling": cooling}


def clock_rate():
    lines = (SYS / "kernel/debug/clk/clk_summary").read_text().splitlines()
    rows = [line.split() for line in lines if re.match(r"^\s*pl0_ref\s", line)]
    require(len(rows) == 1 and int(rows[0][4]) > 0, "cannot read pl0_ref")
    return int(rows[0][4])


if __name__ == "__main__":
    print(json.dumps(wait_quiet()))
