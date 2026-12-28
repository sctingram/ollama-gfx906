#!/usr/bin/env python3
"""GPU smoke test of experimental port 11435 ONLY; handles thinking models."""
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


def validate_generation(reply):
    if reply.get('error') or reply.get('done') is not True:
        raise RuntimeError(f'invalid generation response: {reply.get("error") or reply}')
    if not reply.get('response') and not reply.get('thinking'):
        raise RuntimeError('generation has neither response nor thinking')
    if (reply.get('eval_count') or 0) < 1 or (reply.get('eval_duration') or 0) <= 0:
        raise RuntimeError('generation had no output tokens or valid timing')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='qwen3.5:9b')
    parser.add_argument('--require-full-offload', action='store_true')
    args = parser.parse_args()
    version = request('/api/version').get('version')
    print('version:', version)
    if version != lock_value('OLLAMA_VERSION'):
        raise RuntimeError('experimental server is not the locked Ollama version')
    models = request('/api/tags').get('models', [])
    if not any(args.model in (m.get('name'), m.get('model')) for m in models):
        raise RuntimeError('model absent from experimental server; pull with OLLAMA_HOST=127.0.0.1:11435')
    body = {'model': args.model, 'prompt': 'Respond with the word OK.',
            'think': False, 'stream': False, 'keep_alive': '10m',
            'options': {'num_predict': 128, 'temperature': 0, 'seed': 42}}
    reply = request('/api/generate', body)
    validate_generation(reply)
    print('generated tokens:', reply.get('eval_count'))
    print('generated text:', repr(reply.get('response', '')[:160]))
    if reply.get('thinking') and not reply.get('response'):
        print('NOTE: thinking-only reply; API generation passed, response text not validated')
    ps = docker_exec('ollama ps')
    print('ollama ps:\n' + ps)
    if args.require_full_offload and '100% GPU' not in ps:
        raise RuntimeError('100% GPU offload not confirmed')
    maps = docker_exec('for d in /proc/[0-9]*; do grep -qa llama-server "$d/cmdline" 2>/dev/null && cat "$d/maps"; done | grep -E "libggml-hip|librocblas|libamdhip64" | sed "s/.* //" | sort -u')
    print('runner libraries:\n' + maps)
    for lib in ('libggml-hip.so', 'librocblas.so.5'):
        paths = [p for p in maps.split() if lib in p]
        if not paths: raise RuntimeError(f'{lib} not mapped by llama-server (CPU fallback?)')
        if any(not p.startswith(RUNNER_DIR) for p in paths):
            raise RuntimeError(f'{lib} loaded from outside {RUNNER_DIR}: {paths}')
    logs = subprocess.run(['docker', 'logs', CONTAINER], text=True, capture_output=True, check=True)
    if 'gfx906' not in logs.stdout + logs.stderr:
        raise RuntimeError('server log does not mention gfx906 device')
    print('GPU smoke test passed; long context and Hermes tool calling remain separate tests.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, urllib.error.URLError, subprocess.CalledProcessError) as error:
        sys.exit(f'FAIL: {error}')
