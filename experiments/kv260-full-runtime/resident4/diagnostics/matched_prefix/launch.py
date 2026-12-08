"""Run the supplemental workload in a separate img03 deployment using the verified rollback lifecycle."""
import argparse
import hashlib
import os
from pathlib import Path
import shlex

DEPLOY_SHA = "4eaa72d5f057c69fe59291027c71d84f76908669701fc008d2372556fe5dec77"


def wrapper(source, probe, cohort):
    if hashlib.sha256(source).hexdigest() != DEPLOY_SHA:
        raise ValueError("unreviewed deployment lifecycle")
    script = source.decode()
    leaf = '/usr/bin/timeout -k 15 2100 /usr/bin/taskset -c 3 /usr/bin/python3 -I -B trial.py measure "$out" 8>&- 9>&-'
    preprogram = 'taskset -c 3 python3 -I -B board_state.py > "$out/preprogram.json"'
    if script.count(leaf) != 1 or script.count(preprogram) != 1:
        raise ValueError("deployment lifecycle layout")
    call = ('/usr/bin/timeout -k 15 2100 /usr/bin/taskset -c 3 /usr/bin/python3 -I -B '
            + shlex.quote(str(probe)) + ' --bundle "$bundle" --out "$out/probe" --cohort '
            + shlex.quote(str(cohort)))
    return script.replace(preprogram, call + ' --admit-only 8>&- 9>&-\n' + preprogram).replace(
        leaf, call + ' --lease-fd 9 8>&-')


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", required=True, type=Path)
    p.add_argument("--manifest-sha256", required=True)
    p.add_argument("--cohort", required=True, type=Path)
    a = p.parse_args()
    deploy = a.bundle.resolve(strict=True)/"deploy.sh"
    probe = Path(__file__).resolve().with_name("probe.py")
    # The administrative runner and its support files must live outside the sealed benchmark bundle.
    for item in (probe, Path(__file__).resolve(), *probe.parents):
        if item.stat().st_uid != 0 or item.stat().st_mode & 0o022:
            raise ValueError("install diagnostic scripts in a root-owned non-writable path")
    script = wrapper(deploy.read_bytes(), probe, a.cohort.resolve(strict=True))
    # Preserve original $0 so all bundle/membership, lease, ACL, quiescence and rollback checks run as written.
    os.execve("/bin/bash", ["/bin/bash", "-c", script, str(deploy), a.manifest_sha256, "measure"],
              {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "HOME": "/root"})
