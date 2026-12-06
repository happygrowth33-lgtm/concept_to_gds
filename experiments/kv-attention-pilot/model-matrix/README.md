# Two-round model instrumentation run

On December 6, 2026, the harness submitted one fixed integer dot-product problem to two explicit Claude Code model aliases in each of two rounds. Both models ran concurrently within each round. The second round repeated the same task. Each invocation had low effort, a 45-second timeout, a $0.50 CLI budget limit and an empty tool list. Both received the same system instruction, “Calculate exactly and give the requested answer.” The prompt and the resolved model ID reported by Claude Code 2.1.337 are in each record.

All four invocations completed and returned the numerical answer −5. Fable returned the signed integer alone both times. Sonnet supplied additional text both times, which failed the predeclared output contract. This experiment measures harness bookkeeping, CLI behavior and exact answer-format compliance for one prompt. It contains no KV260 run, hardware inference rate or adaptation between rounds.

| Round | Model | Exact output contract | Wall time (s) | Input tokens | Output tokens | Provider-reported USD |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 1 | claude-fable-5-2 | Pass | 2.360 | 669 | 4 | 0.010848 |
| 1 | claude-sonnet-5-5 | Fail | 2.977 | 672 | 25 | 0.002934 |
| 2 | claude-fable-5-2 | Pass | 1.861 | 670 | 4 | 0.010864 |
| 2 | claude-sonnet-5-5 | Fail | 2.717 | 673 | 51 | 0.003198 |

Input totals include newly written and cached tokens. The USD column totals $0.027844. Subscription allocation and invoiced cost are unknown. Each metric record includes provider API duration separately from CLI wall time. The native stdout hash identifies the locally observed transport result. Published evidence contains the response to this arithmetic problem and omits the native session envelope.

## Replay the contract

From this directory, use Python 3 to verify the prompt and response digests and independently recompute every verdict. Replay uses the recorded responses and costs no provider calls.

```sh
python3 - <<'PY'
import hashlib
import json
from pathlib import Path

def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

expected = str(sum(q*k for q, k in zip((-3, 2, 1, 0), (2, -1, 3, 0))))
paths = sorted(Path("meter").glob("*/metrics.json"))
assert len(paths) == 4
for path in paths:
    run = json.loads(path.read_text())
    observed = run["validator"]["observed"]
    assert digest(run["prompt"]) == run["prompt_sha256"]
    assert digest(observed) == run["observed_utf8_sha256"]
    assert run["validator"]["expected"] == expected
    passed = run["status"] == "completed" and observed.strip() == expected
    assert passed == run["validator"]["passed"]
    print(run["round_id"], run["model"], "PASS" if passed else "FAIL")
PY
```
