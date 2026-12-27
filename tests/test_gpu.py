#!/usr/bin/env python3
"""Explicit live test. Defaults only to experimental localhost port 11435."""
import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request


def request(url, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default='http://127.0.0.1:11435')
    parser.add_argument('--model', default='qwen3.5:9b')
    parser.add_argument('--require-full-offload', action='store_true')
    args = parser.parse_args()
    if not args.url.startswith('http://127.0.0.1:11435'):
        parser.error('Live test intentionally targets only localhost:11435; do not test stable/Hermes service')
    version = request(args.url + '/api/version')
    print('version:', version)
    if version.get('version') != '0.40.21':
        raise RuntimeError('Unexpected Ollama version')
    models = request(args.url + '/api/tags').get('models', [])
    if not any(m.get('name') == args.model or m.get('model') == args.model for m in models):
        raise RuntimeError('Model not found on EXPERIMENTAL server. Pull it there first: '
                           'OLLAMA_HOST=127.0.0.1:11435 ollama pull ' + args.model)
    body = {'model': args.model, 'prompt': 'Respond with the word OK.',
            'stream': False, 'keep_alive': '10m',
            'options': {'num_predict': 24, 'temperature': 0, 'seed': 42}}
    response = request(args.url + '/api/generate', body)
    if response.get('error') or response.get('done') is not True or not response.get('response'):
        raise RuntimeError(f'Invalid response: {response}')
    print('generated tokens:', response.get('eval_count'))
    print('generated text:', repr(response['response'][:160]))
    ps = subprocess.run(['docker', 'exec', 'ollama-gfx906-test', 'ollama', 'ps'],
                        check=True, text=True, capture_output=True).stdout
    print('ollama ps:', ps)
    if args.require_full_offload and '100% GPU' not in ps:
        raise RuntimeError('100% GPU offload not confirmed. Check VRAM, rocBLAS and log errors.')
    print('GPU smoke test succeeded; model correctness and long context not yet proven.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, urllib.error.URLError, subprocess.CalledProcessError) as error:
        sys.exit(f'FAIL: {error}')
