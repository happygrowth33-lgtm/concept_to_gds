"""Differentially test the frozen board runner's real phase predicate."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace
import check_events
from audit_raw import audit

here = Path(__file__).resolve().parent
source = ast.parse((here/"input/combo_trial.py").read_text())
runner = next(n for n in source.body if getattr(n, "name", None) == "run")
start = next(i for i,n in enumerate(runner.body) if isinstance(n, ast.Assign)
             and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "phases")
subset = ast.Module(body=[*filter(lambda n: getattr(n,"name",None) in ("logs","require"), source.body),
                          *runner.body[start:start+3]], type_ignores=[])
predicate = compile(subset, "combo_trial.py:head_predicate", "exec")
prior = here.parent.parent/"kv260-max-campaign/khh1-img-02-213m/physical/model"
r = next(r for r in map(json.loads,(prior/"runs.jsonl").read_text().splitlines())
         if (r["prompt"],r["arm"],r["round"]) == ("short","pl",1))
raw = (prior/"1-pl-short.stderr").read_text()
line = next(s for s in raw.splitlines() if s.startswith("KHH_HOOK phase=decode"))
decision = next(s for s in raw.splitlines() if s.startswith("KHH_DECISION phase=prefill"))
tests = {
    "unmodified_prior_board": raw,
    "synthetic_wrong_hook_call_count": raw.replace(line,line.replace("calls=15","calls=0")),
    "synthetic_extra_failing_duplicate": raw.replace(line,line.replace("errors=0","errors=1")+"\n"+line),
    "synthetic_wrong_winner_with_exact_client_output": raw.replace(decision,decision.replace("token=9079","token=9080")),
    "synthetic_decode_full_fallback_with_stale_certificates":
        raw.replace(line,line.replace("certified=15 fallback=0","certified=0 fallback=15")),
}
for label, data in tests.items():
    try:
        exec(predicate, {"result": SimpleNamespace(stderr=data)})
        runner_accepts = True
    except ValueError:
        runner_accepts = False
    agy_errors, fb, _ = check_events.check_khh_stderr(data)
    try:
        audit(r, data, False)
        raw_errors = []
    except ValueError as exc:
        raw_errors = [str(exc)]
    print(json.dumps(dict(test=label, runner_head_predicate=runner_accepts,
                          agy_errors=agy_errors, raw_errors=raw_errors, fallback=fb)))
    assert runner_accepts
    assert (not agy_errors and not raw_errors) == (label == "unmodified_prior_board")
