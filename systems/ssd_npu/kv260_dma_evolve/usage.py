"""Join each native CLI invocation once and preserve what each provider reports."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load(path):
    return json.loads(path.read_text())


def job(name, provider, model, usage, seconds, list_usd, source):
    return dict(job=name, provider=provider, model=model, usage=usage, seconds=seconds,
                provider_list_usd=list_usd, billed_usd=None, receipt=str(source.relative_to(ROOT)))


def agy_usage(native):
    if native is None:
        return None
    return dict(input_tokens=native['input_tokens'], cache_read_tokens=native.get('cache_read_tokens'),
                cache_write_tokens=None, output_tokens=native['output_tokens'],
                reasoning_tokens_in_output=native.get('thinking_tokens'),
                accounted_tokens=native['total_tokens'])


def collect():
    jobs = []
    normalized = sorted((ROOT/'continuation').glob('round-*/metrics.json'))
    normalized.extend(sorted((ROOT/'search/history').glob('g*/usage.json')))
    for path in normalized:
        report = load(path)
        v = report['usage']
        usage = dict(input_tokens=v['input_tokens'], cache_read_tokens=v['cached_input_tokens'],
                     cache_write_tokens=v['cache_write_input_tokens'], output_tokens=v['output_tokens'],
                     reasoning_tokens_in_output=v['reasoning_output_tokens'], accounted_tokens=v['total_tokens'])
        name = '/'.join(path.relative_to(ROOT).parts[:-1])
        jobs.append(job(name, 'Claude', report['model'], usage, report['elapsed_s'],
                        report['cost']['provider_reported_usd'], path))
    for path in sorted((ROOT/'peers').glob('claude-*.json')):
        report = load(path)
        for model, v in report['modelUsage'].items():
            counts = [v[k] for k in ('inputTokens','cacheReadInputTokens','cacheCreationInputTokens','outputTokens')]
            usage = dict(input_tokens=sum(counts[:3]), cache_read_tokens=counts[1], cache_write_tokens=counts[2],
                         output_tokens=counts[3], reasoning_tokens_in_output=v.get('thinkingTokens'),
                         accounted_tokens=sum(counts))
            # Current receipts each identify one model. Sharing a call duration across models needs attribution.
            if len(report['modelUsage']) != 1:
                raise ValueError('multi-model call needs explicit deduplication')
            jobs.append(job(path.stem,'Claude',model,usage,report['duration_ms']/1000,v['costUSD'],path))
            jobs[-1]['external_elapsed_s'] = report.get('external_elapsed_s')
    path = ROOT/'peers/agy-sw.json'
    for i, d in enumerate(load(path), 1):
        jobs.append(job(f"agy-transport-{i}-{d['status']}", 'Antigravity', d['model'], agy_usage(d['reported_tokens']),
                        d.get('elapsed_s'), None, path))
    path = ROOT/'decode/provider.json'
    d = load(path)
    jobs.append(job('agy-head-review','Antigravity',d['model'],agy_usage(d['usage']),d['duration_s'],None,path))
    for name in ('roofline','gqa'):
        path = ROOT / 'peers' / ('agy-'+name+'.json')
        d = load(path)
        jobs.append(job('agy-'+name,'Antigravity',d['model'],agy_usage(d['usage']),d['elapsed_s'],None,path))
    return jobs


def totals(rows):
    known_costs = [r['provider_list_usd'] for r in rows if r['provider_list_usd'] is not None]
    return dict(calls=len(rows), calls_with_token_receipt=sum(r['usage'] is not None for r in rows),
                known_tokens=sum(r['usage']['accounted_tokens'] for r in rows if r['usage'] is not None),
                total_per_call_seconds_known=sum(r['seconds'] for r in rows if r['seconds'] is not None),
                calls_with_list_cost=len(known_costs), known_list_usd=sum(known_costs) if known_costs else None,
                billed_usd=None)


if __name__ == '__main__':
    rows = collect()
    summary = totals(rows)
    providers = {p:totals([r for r in rows if r['provider']==p]) for p in sorted({r['provider'] for r in rows})}
    print(json.dumps(dict(jobs=rows,providers=providers,**summary,known_claude_list_usd=providers['Claude']['known_list_usd'],
        scope='Only scoped native receipts. Claude input totals include cache reads/writes. Antigravity input and total follow its native report; cache reads are shown separately. Reasoning is included in output where exposed. The timeout has no receipt. Codex coordinator, board operation, EDA and any other unmetered work remain unpriced. Summed concurrent session durations exceed elapsed campaign time when they overlap.'),indent=2))
