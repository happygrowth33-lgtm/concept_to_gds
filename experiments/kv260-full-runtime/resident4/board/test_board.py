"""Exercise shipping gates offline. No board commands or devices are used."""
import argparse
import copy
from pathlib import Path
import subprocess
import tempfile

import board_state
import package
import trial


def refuses(expected, operation):
    try:
        operation()
    except (AssertionError, ValueError) as exc:
        assert expected in str(exc), str(exc)
        print("PASS refusal", expected)
    else:
        raise AssertionError("accepted mutation: " + expected)


def trace(oracle):
    expected = oracle[1]
    inputs = expected["prompt_ids"] + expected["output_ids"][:-1]
    commands, receipts, fences = [], [], []
    for i in range(1+len(inputs)):
        gather = i >= len(expected["prompt_ids"])
        code = (545 if gather else 542) if i else 1
        status = (10 if gather else 2) if i else 18
        value = expected["output_ids"][i-len(expected["prompt_ids"])] if gather else 0
        pc = code if i else 0
        receipts.append([status, int(gather), value, code, code, 0, 111, pc])
        fences.append([status, 3, 0, 1])
        cmd = dict(command="TOKEN" if i else "BEGIN", epoch=2, issued=code, retired=code, last_pc=pc, cycles=111)
        if i:
            cmd.update(position=i-1, input=inputs[i-1], gather=gather, output=value if gather else None)
        commands.append(cmd)
    return dict(**expected, cpu_numeric_backend=False, staged={"1":106536960,"2":223744,"3":178257920,"6":4194304},
                commands=commands, raw_command_receipts=receipts, quiet_after_command=fences)


def module_gate(temp):
    shell = (package.HERE / "deploy.sh").read_text()
    check = shell[shell.index("verify_module() {"):shell.index("\nrollback()")]
    fixture = temp / "module fixture"
    (fixture / "firmware").mkdir(parents=True)
    image = fixture / "firmware" / (package.APP+".bit.bin")
    image.write_bytes(b"synthetic board preflight")
    sha = package.sha(image)
    env = """set -eu -o pipefail
bundle=$1; app=$2; module=gde1_ffn4
fixture_geometry=$3; fixture_kernel=$4; fixture_image=$5
modinfo() {
    [[ $3 == "$bundle/$module.ko" ]] || return 1
    case $2 in
        name) echo gde1_ffn4;;
        gd4_geometry) echo "$fixture_geometry";;
        vermagic) echo "$fixture_kernel SMP aarch64";;
        gd4_image) echo "$fixture_image";;
    esac
}
"""
    target_kernel = subprocess.check_output(["uname", "-r"], text=True).strip()
    for geometry, kernel, digest, expected in (
        (package.GEOMETRY, target_kernel, sha, 0),
        ("bb13291aa503f69fe24be08556505ad81cd58f9a994e279ba963606ed8cb65e0", target_kernel, sha, 1),
        ("1104d75e7e280566fa5beb4e93bcba52399a430ed9ba720daf8ff6149abf7aa8", target_kernel, sha, 1),
        (package.GEOMETRY, "wrong-kernel", sha, 1),
        (package.GEOMETRY, target_kernel, "", 1),
    ):
        proc = subprocess.run(["bash", "-c", env+check+"\nverify_module", "test", str(fixture), package.APP,
                               geometry, kernel, digest], cwd=temp, capture_output=True)
        assert proc.returncode == expected, (proc, expected)
    print("PASS board module gate: exact kernel/geometry/image, v2/v3 geometries, former kernel and empty table")


def rollback(temp):
    # Exercise the actual deployed recovery function, replacing effects with a recorder.
    shell = (package.HERE / "deploy.sh").read_text()
    func = shell[shell.index("rollback() {"):shell.index("\nrestore()")]
    template = '''
set -u
node=/dev/null
module=fixture-never-loaded
app=kv260-gemma-resident-ffn4-m4-rl1
starter=k26-starter-kits
observed_image=$app.bit.bin
exec 3>"$1"
setfacl() { echo revoke >&3; }
stat() { echo 0:600; }
firmware() { echo "$observed_image"; }
await_image() { echo "await:$1" >&3; [[ $observed_image == "${1:+$1.bit.bin}" ]]; }
bind_driver() { echo bind >&3; }
idle() { echo "idle:$1" >&3; FIXTURE_IDLE; }
rmmod() { echo rmmod >&3; node=fixture-missing; }
xmutil() {
    echo "xmutil:$*" >&3
    case $1 in unloadapp) observed_image=;; loadapp) observed_image=$2.bit.bin;; esac
}
'''
    for drained, want in ((True,86),(False,72)):
        pre = template.replace('FIXTURE_IDLE', 'true' if drained else 'false')
        log = temp / ("drained" if drained else "busy")
        r = subprocess.run(["bash", "-c", pre + func + "\nrollback 86", "sh", str(log)], capture_output=True)
        assert r.returncode == want, (r,log.read_text())
        events = log.read_text().splitlines()
        assert events[:4] == ["revoke","await:kv260-gemma-resident-ffn4-m4-rl1","bind","idle:unbind"]
        if drained:
            assert events[4:] == ["rmmod","xmutil:unloadapp 0","await:","await:","xmutil:loadapp k26-starter-kits",
                                  "await:k26-starter-kits"]
        else:
            assert len(events) == 4
        print("PASS rollback",drained,want,events)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--fixture-product", type=Path, required=True)
    p.add_argument("--search", type=Path, required=True)
    p.add_argument("--heldout", type=Path, required=True)
    a = p.parse_args()
    refuses("fixture refused", lambda: package.admit(a.fixture_product))
    assert board_state.maintenance(["/usr/bin/python3", "/usr/bin/unattended-upgrade"])
    assert board_state.maintenance(["/usr/bin/apt-get", "update"])
    assert not board_state.maintenance(["/usr/bin/python3","/usr/share/unattended-upgrades/unattended-upgrade-shutdown","--wait-for-signal"])
    print("PASS active apt detection and idle shutdown helper")
    with tempfile.TemporaryDirectory() as root:
        tmp = Path(root)
        module_gate(tmp)
        rollback(tmp)
        (tmp/"oracles").mkdir()
        for n, src in (("ollama.json",a.search),("holdout.json",a.heldout)):
            package.copy(src, tmp/"oracles"/n, package.ORACLES[n])
        trial.HERE = tmp
        for n in ("short","storage","holdout"):
            oracle = trial.oracle(n)
            valid = trace(oracle)
            result = trial.audit(valid, oracle[1], 2)
            print("PASS matched",n,result)
            for key, mutate, error in (
                ("delivered_hex",lambda x:x+"00","oracle mismatch"),
                ("raw_command_receipts", lambda x:[*x[:-1],x[-1][:4]+[0]+x[-1][5:]], "driver receipt"),
                ("quiet_after_command", lambda x:[*x[:-1],[10,1,0,1]], "driver receipt"),
                ("cpu_numeric_backend",lambda _:True,"host fallback"),
                ("staged",lambda x:{**x,"7":16},"staging"),
            ):
                mutated = copy.deepcopy(valid)
                mutated[key] = mutate(mutated[key])
                refuses(error, lambda:trial.audit(mutated,oracle[1],2))
    print("PASS offline only; no board, image programming, physical tokens or physical timing")


if __name__ == "__main__":
    main()
