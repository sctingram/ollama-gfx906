#!/usr/bin/env python3
"""Live GPU smoke test against the EXPERIMENTAL server only (127.0.0.1:11435).

Checks: version, model presence, a short generation, 100% GPU in `ollama ps`,
that the runner process mapped libggml-hip/librocblas from rocm_v7_2, and that
the server log reports a gfx906 device. Never contacts port 11434.
"""
import argparse
import json
import pathlib
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONTAINER = 'ollama-gfx906-test'
URL = 'http://127.0.0.1:11435'
RUNNER_DIR = '/usr/lib/ollama/rocm_v7_2/'


def lock_value(key):
    for line in (ROOT / 'versions.lock').read_text().splitlines():
        if line.startswith(key + '='):
            return line.split('=', 1)[1].strip()
    raise RuntimeError(f'{key} missing from versions.lock')


def request(path, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def docker_exec(script):
    return subprocess.run(['docker', 'exec', CONTAINER, 'sh', '-c', script],
                          check=True, text=True, capture_output=True).stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='qwen3.5:9b')
    parser.add_argument('--require-full-offload', action='store_true')
    args = parser.parse_args()

    expected = lock_value('OLLAMA_VERSION')
    version = request('/api/version').get('version')
    print('version:', version)
    if version != expected:
        raise RuntimeError(f'expected Ollama {expected}, got {version}')

    models = request('/api/tags').get('models', [])
    if not any(args.model in (m.get('name'), m.get('model')) for m in models):
        raise RuntimeError('model not on the EXPERIMENTAL server; pull it there first: '
                           'OLLAMA_HOST=127.0.0.1:11435 ollama pull ' + args.model)

    body = {'model': args.model, 'prompt': 'Respond with the word OK.', 'stream': False,
            'keep_alive': '10m', 'options': {'num_predict': 24, 'temperature': 0, 'seed': 42}}
    response = request('/api/generate', body)
    if response.get('error') or response.get('done') is not True or not response.get('response'):
        raise RuntimeError(f'invalid response: {response}')
    print('generated tokens:', response.get('eval_count'))
    print('generated text:', repr(response['response'][:160]))

    ps = docker_exec('ollama ps')
    print('ollama ps:\n' + ps)
    if args.require_full_offload and '100% GPU' not in ps:
        raise RuntimeError('100% GPU offload not confirmed')

    # Which libraries did the running llama-server actually map?
    maps = docker_exec(
        'for d in /proc/[0-9]*; do '
        'grep -qa llama-server "$d/cmdline" 2>/dev/null && cat "$d/maps"; '
        'done | grep -E "libggml-hip|librocblas|libamdhip64" | sed "s/.* //" | sort -u')
    print('runner libraries:\n' + maps)
    for lib in ('libggml-hip.so', 'librocblas.so.5'):
        paths = [p for p in maps.split() if lib in p]
        if not paths:
            raise RuntimeError(f'{lib} not mapped by llama-server (CPU fallback?)')
        if any(not p.startswith(RUNNER_DIR) for p in paths):
            raise RuntimeError(f'{lib} loaded from outside {RUNNER_DIR}: {paths}')

    logs = subprocess.run(['docker', 'logs', CONTAINER], text=True, capture_output=True)
    if 'gfx906' not in logs.stdout + logs.stderr:
        raise RuntimeError('server log does not mention a gfx906 device')
    print('GPU smoke test passed. Long context, tool calling and output equivalence are separate tests.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, urllib.error.URLError, subprocess.CalledProcessError) as error:
        sys.exit(f'FAIL: {error}')
