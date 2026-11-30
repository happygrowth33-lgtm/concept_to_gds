#!/usr/bin/env python3
"""Run the pinned ORFS stream-out script with the KLayout Python bindings."""
import argparse
from pathlib import Path
import runpy
import sys

import klayout.db

if sys.argv[1:] == ["-v"]:
    print(f"KLayout {klayout.db.__version__}")
    sys.exit(0)

parser = argparse.ArgumentParser()
parser.add_argument("-zz", action="store_true")
parser.add_argument("-rd", action="append", default=[])
parser.add_argument("-r", required=True, type=Path)
args = parser.parse_args()
if args.r.name != "def2stream.py":
    parser.error("this runner supports ORFS DEF-to-GDS stream-out only")
settings = dict(entry.split("=", 1) for entry in args.rd)
runpy.run_path(str(args.r), init_globals=settings)
sys.exit("ORFS stream-out exited without reporting a result")
