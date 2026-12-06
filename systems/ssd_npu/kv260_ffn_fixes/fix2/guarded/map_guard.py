"""Run the released Fix 2 mapper unchanged in source order and options, on rev1/rev2."""
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
import map as shared

shared.HERE=ROOT
sys.argv=[sys.argv[0],"--original",str(ROOT.parent/"rtl")]
shared.main()
