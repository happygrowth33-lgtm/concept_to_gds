from pathlib import Path
import json
p=Path('build/kv260-gemma-live-ffn/board/prefill-live');out={}
for n in ('short','storage'):
 raw=json.loads((p/(n+'-summary.json')).read_text())
 base=json.loads((p/(n+'-off.json')).read_text())
 prof=json.loads((p/(n+'-on.json')).read_text())
 metrics=[v for v in raw['per_layer'] if v['phase']=='prefill' and v['weight'] in ('blk.0.ffn_gate.weight','blk.0.ffn_up.weight')]
 whole=sum(v['wall_ns'] for v in metrics)
 out[n]=dict(inputs=len(prof["prompt_ids"]),first_token=prof["output_ids"][0],profiled_prefill_ms=prof["prefill_s"]*1000,
  matched_uninstrumented_prefill_ms=base["prefill_s"]*1000,layer0_gate_up_ms=whole/1e6,
  fraction_of_prefill=whole/1e9/prof["prefill_s"],max_prefill_speedup_if_free=1/(1-whole/1e9/prof["prefill_s"]),operators=metrics)
print(json.dumps(out,indent=2))
