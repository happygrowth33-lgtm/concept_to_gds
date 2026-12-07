"""Join uniquely scoped native engineering receipts. Missing price/usage remains null."""
from pathlib import Path
import json

P=Path(__file__).resolve().parent
read=lambda f:json.loads(f.read_text())
jobs=[]
def row(job,model,count,seconds,usd):
    jobs.append(dict(job=job,model=model,cache_inclusive_total_tokens=count,seconds=seconds,provider_list_usd=usd,billed_usd=None))
for path in sorted((P/'continuation').glob('round-*/metrics.json'))+sorted((P/'search/history').glob('g*/usage.json')):
    x=read(path);row(str(path.relative_to(P)),x['model'],x['usage']['total_tokens'],x['elapsed_s'],x['cost']['provider_reported_usd'])
for path in sorted((P/'peers').glob('claude-*.json')):
    v=read(path)
    m=next(iter(v['modelUsage']));a=v['modelUsage'][m]
    row(path.name,m,sum(a[k] for k in ('inputTokens','cacheCreationInputTokens','cacheReadInputTokens','outputTokens')),v['duration_ms']/1000,a['costUSD'])
for n,d in enumerate(read(P/'peers/agy-sw.json')):
    u=d['reported_tokens'];row('agy-transport-'+str(n+1)+'-'+d['status'],d['model'],u['total_tokens'] if u else None,d.get('elapsed_s'),None)
d=read(P/'decode/provider.json');row('agy-head-review',d['model'],d['usage']['total_tokens'],d['duration_s'],None)
for name in ('roofline', 'gqa'):
    d = read(P / 'peers' / ('agy-' + name + '.json'))
    row('agy-' + name, d['model'], d['usage']['total_tokens'], d['elapsed_s'], None)
print(json.dumps(dict(jobs=jobs,known_tokens=sum(x['cache_inclusive_total_tokens'] for x in jobs if x['cache_inclusive_total_tokens'] is not None),
    total_per_call_seconds_known=sum(x['seconds'] for x in jobs if x['seconds'] is not None),
    known_claude_list_usd=sum(x['provider_list_usd'] for x in jobs if x['provider_list_usd'] is not None),
    billed_usd=None,scope='Only listed receipts; Claude totals include cache reads and writes. AGY totals use native total_tokens, with cache_read_tokens separately reported in the native receipt (do not add them), thinking included in output. One timed-out call has no receipt. Codex coordinator, board operator, integration, EDA and any unreported calls are unpriced. Overlapping provider times are not campaign duration.'),indent=2))
