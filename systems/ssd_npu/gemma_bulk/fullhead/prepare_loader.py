"""Specialize the reviewed KHC1 deployment sequence for the isolated KHH1 candidate."""
from pathlib import Path
import sys
here = Path(__file__).resolve().parent
s = (here.parent / "physical_khc.sh").read_text()
for k,v in [("app=kv260-q8-row","app=kv260-head"),("/root/.kv260-khc.","/root/.kv260-khh."),
            ("/sys/module/khb","/sys/module/khh"),("$base/driver/khb.ko","$base/fullhead/driver/khh.ko"),
            ("khb.ko","khh.ko"),("rmmod khb","rmmod khh"),("for size in 170 32","for size in 176"),
            ('"$base/user_trial.sh" KHC1','"$base/fullhead/user_trial.sh" KHH1'),
            ("timeout -k 15 600","timeout -k 20 1200")]:
    if k not in s: raise ValueError("base wrapper mismatch: "+k)
    s=s.replace(k,v)
if sys.argv[2:] == ["KHH2"]:
    for old, new in (("app=kv260-head", "app=kv260-head4"), ("kv260-khh.", "kv260-khh2."),
                     ("/sys/module/khh", "/sys/module/khh2"), ("khh.ko", "khh2.ko"),
                     ("rmmod khh", "rmmod khh2"), ("/fullhead/", "/fullhead4/"),
                     ('user_trial.sh" KHH1', 'user_trial.sh" KHH2')):
        if old not in s:
            raise ValueError("KHH1 wrapper mismatch: "+old)
        s = s.replace(old, new)
elif sys.argv[2:]:
    raise ValueError("unknown head image")
Path(sys.argv[1]).write_text(s)
