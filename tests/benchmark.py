#!/usr/bin/env python3
"""Repeat the supplied baseline request against the experimental endpoint only.

This tool NEVER calls the stable 11434 port. Run when all other GPU jobs are idle.
"""
import json
import pathlib
import statistics
import sys
import urllib.request

BASE = pathlib.Path(__file__).resolve().parent
baseline = json.loads((BASE / 'baseline.json').read_text())
url = 'http://127.0.0.1:11435/api/generate'
model = sys.argv[1] if len(sys.argv) > 1 else baseline['model']
body = {'model': model, 'prompt': baseline['prompt'], 'stream': False,
        'keep_alive': '10m',
        'options': {'num_ctx': baseline['context'], 'num_predict': 512,
                    'temperature': 0, 'seed': 42}}
results = []
for i in range(3):
    request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=1800) as response:
        sample = json.load(response)
    if sample.get('error') or not sample.get('done') or not sample.get('eval_duration'):
        sys.exit(f'Run {i + 1} failed: {sample.get("error", "missing completion/timing")}')
    entry = {
        'run': i + 1,
        'generation_tps': sample['eval_count'] * 1e9 / sample['eval_duration'],
        'prompt_tps': (sample.get('prompt_eval_count', 0) * 1e9 /
                       sample['prompt_eval_duration'] if sample.get('prompt_eval_duration') else None),
        'generated_tokens': sample['eval_count'],
        'total_duration_ns': sample.get('total_duration'),
        'load_duration_ns': sample.get('load_duration'),
    }
    results.append(entry)
    print(json.dumps(entry), flush=True)

summary = {
    'url': url, 'model': model, 'results': results,
    'warmed_generation_mean_tps': statistics.mean(x['generation_tps'] for x in results[1:]),
    'stable_warmed_generation_mean_tps': statistics.mean(baseline['generation_tps'][1:]),
    'baseline_note': 'Prior user-supplied numbers, not contemporaneous samples',
    'full_offload': 'Check manually with docker exec ollama-gfx906-test ollama ps',
}
print(json.dumps(summary, indent=2))
output = BASE.parent / 'results'; output.mkdir(exist_ok=True)
(output / 'benchmark-experimental.json').write_text(json.dumps(summary, indent=2) + '\n')
