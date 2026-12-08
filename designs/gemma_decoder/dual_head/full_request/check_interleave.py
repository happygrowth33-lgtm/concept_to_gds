"""No model execution. Verify synchronous order, retained claims and fail-closed grants."""
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import interleave as i


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        with patch.object(i,"N4",root/"r2"),patch.object(i,"RMS",root/"rms"),patch.object(i,"require_idle"):
            kwargs=({},root)
            calls=[]
            def ok(_,arm,*args):
                calls.append(arm)
                return {"result":"unit"}
            assert i.execute(*kwargs,ok)["state"]=="complete" and calls==["n4","n4rms"]
            calls.clear()
            def fail(_,arm,*args):
                calls.append(arm)
                raise ValueError("prelaunch control")
            assert i.execute(*kwargs,fail)["state"]=="deferred_before_launch" and calls==["n4"]
            (root/"serial").mkdir()
            (root/"serial/launch-claim.json").write_text("{}")
            assert i.execute(*kwargs,fail)["state"]=="failed_after_launch"
            def second(_,arm,*args):
                if arm=="n4":return {"result":"unit"}
                raise ValueError("missing second gate")
            r=i.execute(*kwargs,second)
            assert r["state"]=="deferred_before_launch" and r["receipts"].keys()=={"n4"}
            (root/"rms").mkdir()
            (root/"rms/dispatch.lock").touch()
            assert i.execute(*kwargs,second)["state"]=="failed_after_launch"
            f=root/"grant.json"
            i.record(f,{"x":1})
            try:i.record(f,{"x":2})
            except FileExistsError:pass
            else:raise ValueError("duplicate publication")
            assert json.loads(f.read_text())=={"x":1}
    print("PASS synchronous N4 then N4RMS, prelaunch tail fallback, no repeat of claimed jobs, immutable grant")

if __name__=="__main__":main()
