#!/usr/bin/env python3
"""Controlled MI50 experiment on port 11435 only. Historical numbers are not A/B."""
import argparse
import datetime
import json
import pathlib
import statistics
import subprocess
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASELINE = json.loads((ROOT / 'tests/baseline.json').read_text())
URL = 'http://127.0.0.1:11435'
CONTAINER = 'ollama-gfx906-test'


def request(path, body=None):
    req = urllib.request.Request(URL + path, data=(json.dumps(body).encode() if body is not None else None),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=1800) as res:
        return json.load(res)


def variant(model, n, context, predict, cache):
    expected = next(line.split('=', 1)[1] for line in (ROOT / 'versions.lock').read_text().splitlines() if line.startswith('OLLAMA_VERSION='))
    actual = request('/api/version').get('version')
    if actual != expected: raise RuntimeError(f'experimental server is {actual}, lock requires {expected}')
    prompt = BASELINE['prompt'] if predict <= 512 else (
        'Write 1000 numbered entries explaining distinct computer architecture '
        'concepts. Each entry must contain at least 40 words. Start at item 1 '
        'and continue sequentially without a conclusion, summary, or stopping '
        'early. Cover CPUs, caches, pipelines, memory, GPUs, and networking.'
    )
    body = {'model': model, 'prompt': prompt, 'think': False,
            'stream': False, 'keep_alive': '10m',
            'options': {'num_ctx': context, 'num_predict': predict, 'temperature': 0, 'seed': 42}}
    runs = []
    ps = ''
    for i in range(n):
        output = request('/api/generate', body)
        count = output.get('eval_count', 0)
        duration = output.get('eval_duration', 0)
        if output.get('error') or output.get('done') is not True or not isinstance(duration, int) or duration <= 0 or count <= 0:
            raise RuntimeError(f'Run {i + 1}: failed/missing completion or timing: {output.get("error")}')
        if output.get('done_reason') not in ('length', 'stop') or count > predict:
            raise RuntimeError(f'Run {i + 1}: abnormal completion: {count} / {output.get("done_reason")}')
        row = {'run': i + 1, 'generated_tokens': count, 'generation_tps': count * 1e9 / duration,
               'prompt_tps': (output.get('prompt_eval_count', 0) * 1e9 / output['prompt_eval_duration'] if output.get('prompt_eval_duration') else None),
               'eval_duration_ns': duration, 'total_duration_ns': output.get('total_duration'),
               'load_duration_ns': output.get('load_duration'), 'prompt_eval_count': output.get('prompt_eval_count'),
               'done_reason': output.get('done_reason'),
               'full_length': count == predict and output.get('done_reason') == 'length',
               'early_stop': count < predict}
        runs.append(row)
        print(json.dumps(row), flush=True)
        ps = subprocess.run(['docker', 'exec', CONTAINER, 'ollama', 'ps'], capture_output=True, text=True, check=True).stdout
        if model not in ps or '100% GPU' not in ps:
            raise RuntimeError(f'Run {i + 1}: GPU offload not confirmed; ollama ps: {ps}')
    return {'model': model, 'endpoint': URL, 'context': context, 'predict': predict, 'think': False,
            'temperature': 0, 'seed': 42, 'kv_cache': cache, 'flash_attention': True, 'num_parallel': 1,
            'ollama_version': actual, 'date_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'ollama_ps': ps, 'runs': runs,
            'warmed_mean_tps': statistics.mean(r['generation_tps'] for r in runs[1:])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default=BASELINE['model'])
    ap.add_argument('--runs', type=int, default=3)
    ap.add_argument('--predict', type=int, default=512)
    ap.add_argument('--context', type=int, default=262144)
    ap.add_argument('--cache', choices=['q4_0', 'q8_0', 'f16'], default='q4_0', help='Label only; must match experimental container env')
    ap.add_argument('--output', default='results/benchmark-experimental.json')
    args = ap.parse_args()
    if args.runs < 3 or args.predict < 1 or args.context < 1: ap.error('runs >= 3, predict >= 1 and context >= 1 required')
    env = subprocess.run(['docker', 'inspect', '-f', '{{range .Config.Env}}{{println .}}{{end}}', CONTAINER], capture_output=True, text=True, check=True).stdout.splitlines()
    actual = dict(x.split('=', 1) for x in env if '=' in x)
    for key, value in [('OLLAMA_KV_CACHE_TYPE', args.cache), ('OLLAMA_FLASH_ATTENTION', '1'), ('OLLAMA_NUM_PARALLEL', '1')]:
        if actual.get(key) != value: ap.error(f'{key} is {actual.get(key)!r}, expected {value!r}; no silent setting mismatch')
    info = variant(args.model, args.runs, args.context, args.predict, args.cache)
    info['historical_reference'] = {'source': BASELINE['provenance'], 'image': BASELINE['image'],
        'warmed_mean_tps': statistics.mean(BASELINE['generation_tps'][1:]),
        'comparable': False, 'reason': 'different sessions; historical thinking mode unspecified'}
    path = ROOT / args.output
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(info, indent=2) + '\n')
    print(json.dumps({'warmed_mean_tps': info['warmed_mean_tps'],
                      'historical_reference_not_comparable_tps': info['historical_reference']['warmed_mean_tps'],
                      'result': str(path)}, indent=2))


if __name__ == '__main__':
    main()
