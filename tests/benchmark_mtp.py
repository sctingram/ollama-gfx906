#!/usr/bin/env python3
"""Isolated Qwen4 MTP A/B benchmark for the existing gfx906 experimental Ollama.

This tool never pulls models or touches the production endpoint/container.
--prepare is an explicit opt-in that creates three disposable model aliases
in the *experimental* Ollama model store only.
"""
import argparse
import datetime as dt
import hashlib
import json
import pathlib
import re
import statistics
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
URL = 'http://127.0.0.1:11435'
CONTAINER = 'ollama-gfx906-test'
BASE = 'qwen4:35b-a3b'
DEPTHS = (0, 2, 4)
MODELS = {d: f'qwen4-mtp-{d}:experiment' for d in DEPTHS}
ORDER = (0, 2, 4, 4, 2, 0)
PROMPTS = {
    512: 'Explain how a computer CPU works in approximately 500 words.',
    2048: 'Write 1000 numbered entries explaining distinct computer architecture concepts. Each entry must contain at least 40 words. Start at item 1 and continue sequentially without a conclusion, summary, or stopping early. Cover CPUs, caches, pipelines, memory, GPUs, and networking.',
}


def docker(*args):
    return subprocess.run(['docker', *args], check=True, capture_output=True, text=True).stdout


def api(path, body=None, timeout=1800):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def locked_version():
    for line in (ROOT / 'versions.lock').read_text().splitlines():
        if line.startswith('OLLAMA_VERSION='):
            return line.split('=', 1)[1].strip()
    raise RuntimeError('OLLAMA_VERSION missing from versions.lock')


def preflight():
    # Inspect the *named test container* before making an API request. Never
    # accept a random service listening at 11435 as the experimental server.
    info = json.loads(docker('inspect', CONTAINER))[0]
    if not info.get('State', {}).get('Running'):
        raise RuntimeError(f'{CONTAINER} is not running')
    ports = info['NetworkSettings']['Ports'].get('11434/tcp', []) or []
    if not any(p.get('HostIp') == '127.0.0.1' and p.get('HostPort') == '11435' for p in ports):
        raise RuntimeError('test container is not bound to 127.0.0.1:11435')
    mounts = info.get('Mounts', [])
    if not any(m.get('Name') == 'ollama_gfx906_models' and m.get('Destination') == '/models' for m in mounts):
        raise RuntimeError('expected experimental model volume /models not found')
    if any(m.get('Name') == 'ollama_models' for m in mounts):
        raise RuntimeError('production model volume mounted in experimental container')
    version = api('/api/version').get('version')
    if version != locked_version():
        raise RuntimeError(f'expected Ollama {locked_version()}, got {version!r}')
    env = dict(item.split('=', 1) for item in info['Config'].get('Env', []) if '=' in item)
    for key, value in [('OLLAMA_KV_CACHE_TYPE', 'q4_0'),
                       ('OLLAMA_FLASH_ATTENTION', '1'),
                       ('OLLAMA_NUM_PARALLEL', '1')]:
        if env.get(key) != value:
            raise RuntimeError(f'{key} must be {value!r} for the documented baseline; got {env.get(key)!r}')
    return {'ollama_version': version, 'container_image': info['Config'].get('Image'),
            'container_image_id': info.get('Image'), 'cache': env.get('OLLAMA_KV_CACHE_TYPE'),
            'flash_attention': env.get('OLLAMA_FLASH_ATTENTION'),
            'num_parallel': env.get('OLLAMA_NUM_PARALLEL')}


def tags():
    return {m.get('name') or m.get('model'): m for m in api('/api/tags').get('models', [])}


def show(model):
    return api('/api/show', {'model': model})


def prepare(base):
    existing = tags()
    if base not in existing:
        raise RuntimeError(f'{base} not installed in experimental model store; no automatic pull')
    for model in MODELS.values():
        if model in existing:
            raise RuntimeError(f'{model} already exists; refusing to overwrite; no changes made')
    # No FROM of a remote registry; only an already installed local model.
    for depth, name in MODELS.items():
        result = api('/api/create', {'model': name, 'from': base,
                                    'parameters': {'draft_num_predict': depth}, 'stream': False})
        if result.get('status') != 'success':
            raise RuntimeError(f'Create {name} did not report success: {result}')
        print(f'Created experimental alias {name} (draft_num_predict={depth})', flush=True)


def inspect_variants(base):
    available = tags()
    if base not in available:
        raise RuntimeError(f'base {base} is not installed; do not silently pull a new digest')
    specs = {}
    for depth, name in MODELS.items():
        if name not in available:
            raise RuntimeError(f'{name} missing; run --prepare once before benchmarking')
        response = show(name)
        params = response.get('parameters') or ''
        modelfile = response.get('modelfile') or ''
        values = re.findall(r'(?im)^\s*(?:PARAMETER\s+)?draft_num_predict\s+(\d+)\s*$', params + '\n' + modelfile)
        if not values or any(int(v) != depth for v in values):
            raise RuntimeError(f'{name} lacks verified draft_num_predict={depth}: {values}')
        specs[depth] = {'model': name, 'digest': available[name].get('digest'),
                        'details': response.get('details'), 'draft_num_predict': depth,
                        'modelfile_sha256': hashlib.sha256(modelfile.encode()).hexdigest()}
    return {'base_model': base, 'base_digest': available[base].get('digest'), 'arms': specs}


def runner_args():
    # Inspect the actual live runner, not a stale docker log from a prior arm.
    script = "for f in /proc/[0-9]*/cmdline; do x=$(tr '\\000' ' ' < \"$f\" 2>/dev/null) || continue; case \"$x\" in *llama-server*) printf '%s\\n' \"$x\" ;; esac; done"
    output = docker('exec', CONTAINER, 'sh', '-c', script)
    lines = [x for x in output.splitlines() if 'llama-server' in x and '--model' in x]
    if len(lines) != 1:
        raise RuntimeError(f'expected one active llama-server; got {len(lines)}: {lines[:2]}')
    return lines[0]


def check_runner(depth, cmdline):
    active = '--spec-type draft-mtp' in cmdline
    n = re.search(r'--spec-draft-n-max\s+(\d+)', cmdline)
    if depth == 0:
        if active or n:
            raise RuntimeError(f'depth=0 did not disable speculation: {cmdline}')
    elif not active or not n or int(n.group(1)) != depth:
        raise RuntimeError(f'depth={depth} did not launch MTP with requested depth: {cmdline}')


def unload(model):
    # Unloads *only* the named experiment alias. Never manipulate production.
    api('/api/generate', {'model': model, 'keep_alive': 0, 'stream': False}, timeout=120)


def benchmark(base, runs, predict, ctx, output):
    dest = ROOT / output
    if dest.exists():
        raise RuntimeError(f'refusing to overwrite existing results: {dest}')
    if not dest.resolve().is_relative_to((ROOT / 'results').resolve()):
        raise RuntimeError('results must be saved under results/ only')
    pre = preflight()
    spec = inspect_variants(base)
    prompt = PROMPTS[predict]
    input_hash = hashlib.sha256(prompt.encode()).hexdigest()
    results = []
    for block, depth in enumerate(ORDER, 1):
        name = MODELS[depth]
        # Clear prior arm's model; a different arm must not share GPU residency.
        if results:
            unload(MODELS[ORDER[block - 2]])
        for run in range(1, runs + 1):
            response = api('/api/generate', {'model': name, 'prompt': prompt,
                'stream': False, 'think': False, 'keep_alive': '10m',
                'options': {'num_ctx': ctx, 'num_predict': predict,
                            'temperature': 0, 'seed': 42}})
            count = response.get('eval_count')
            duration = response.get('eval_duration')
            reason = response.get('done_reason')
            if response.get('done') is not True or not isinstance(duration, int) or duration <= 0 or not isinstance(count, int) or count < 1:
                raise RuntimeError(f'block {block} run {run}: missing completion/timing: {response.get("error")}')
            argv = runner_args()
            check_runner(depth, argv)
            ps = docker('exec', CONTAINER, 'ollama', 'ps')
            if name not in ps or '100% GPU' not in ps:
                raise RuntimeError(f'block {block} run {run}: 100% GPU offload not confirmed: {ps}')
            row = {'block': block, 'draft_num_predict': depth, 'run': run,
                   'model': name, 'eval_count': count, 'eval_duration_ns': duration,
                   'generation_tps': count * 1e9 / duration,
                   'prompt_eval_count': response.get('prompt_eval_count'),
                   'load_duration_ns': response.get('load_duration'),
                   'total_duration_ns': response.get('total_duration'),
                   'done_reason': reason, 'full_length': count == predict and reason == 'length',
                   'runner_spec_verified': True, 'full_gpu_offload_verified': True}
            if not row['full_length']:
                raise RuntimeError(f'block {block} run {run}: stopped before {predict} tokens ({count}, {reason}); not a valid comparison')
            results.append(row)
            print(json.dumps(row), flush=True)
    unload(MODELS[ORDER[-1]])
    warmed = {str(depth): [r['generation_tps'] for r in results
                            if r['draft_num_predict'] == depth and r['run'] > 1]
              for depth in DEPTHS}
    summary = {d: {'warmed_mean_tps': statistics.mean(v),
                   'warmed_median_tps': statistics.median(v), 'warmed_count': len(v)}
               for d, v in warmed.items()}
    off = summary['0']['warmed_mean_tps']
    for d in ('2', '4'):
        summary[d]['change_vs_off_percent'] = 100 * (summary[d]['warmed_mean_tps'] / off - 1)
    record = {'timestamp_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'experiment': 'Qwen4 MTP depth 0 vs 2 vs 4, repeated ABCCBA blocks',
              'production_touched': False, 'hardware_measurement': True,
              'experimental_endpoint': URL, 'preflight': pre, 'model_spec': spec,
              'predict': predict, 'ctx': ctx, 'think': False, 'temperature': 0,
              'seed': 42, 'prompt': prompt, 'prompt_sha256': input_hash,
              'block_order': list(ORDER), 'runs_per_block': runs,
              'summary': summary, 'runs': results,
              'historical_512_tps': 59.3038,
              'historical_2048_tps': 55.9074,
              'historical_is_control': False}
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(record, indent=2) + '\n')
    print('Result:', dest)
    print(json.dumps(summary, indent=2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prepare', action='store_true', help='create three aliases in experimental model volume; no benchmark')
    p.add_argument('--model', default=BASE, help='already installed base model in experimental volume')
    p.add_argument('--predict', type=int, choices=[512, 2048], default=512)
    p.add_argument('--context', type=int, default=262144)
    p.add_argument('--runs', type=int, default=3, help='runs per block (>=3)')
    p.add_argument('--output', default='results/qwen4-mtp-512.json')
    args = p.parse_args()
    if args.runs < 3 or args.context < 1:
        p.error('runs >= 3 and context >= 1 required')
    preflight()
    if args.prepare:
        prepare(args.model)
    else:
        benchmark(args.model, args.runs, args.predict, args.context, args.output)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError, urllib.error.URLError, ValueError, KeyError) as exc:
        sys.exit(f'FAIL: {exc}')
