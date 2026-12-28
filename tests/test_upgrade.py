#!/usr/bin/env python3
"""Offline 0.40.26/MI50 upgrade and isolation assertions."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent

def file(p): return (ROOT / p).read_text()

class Upgrade(unittest.TestCase):
    def test_source_locks(self):
        lock = dict(line.split('=', 1) for line in file('versions.lock').splitlines() if line and not line.startswith('#') and '=' in line)
        self.assertEqual(lock['OLLAMA_VERSION'], '0.40.26')
        self.assertEqual(lock['OLLAMA_COMMIT'], 'e26e8ad74e547a85e3c723c7410cee2ffe87cedf')
        self.assertEqual(lock['LLAMA_CPP_TAG'], 'b13665')
        self.assertEqual(lock['LLAMA_CPP_COMMIT'], '868803eb50d0c014f8c68a6ab94a877e90920416')
        self.assertEqual(lock['ROCM_VERSION'], '7.2.1')
        self.assertEqual(lock['AMDGPU_TARGETS'], 'gfx906')
        self.assertIn(':0.40.26', lock['OFFICIAL_IMAGE'])
        # After host verification, the official image digest is saved in the lock.
        self.assertRegex(lock['OFFICIAL_IMAGE'], r'@sha256:[0-9a-f]{64}$')
        self.assertIn('@sha256:', lock['BUILDER_IMAGE'])
        self.assertIn('@sha256:', lock['RUNTIME_IMAGE'])

    def test_no_production_changes(self):
        runner = file('scripts/run-experimental.sh')
        for token in ('port=11435', 'volume=ollama_gfx906_models', 'container=ollama-gfx906-test', '127.0.0.1:${port}:11434', 'source=${volume},target=/models'):
            self.assertIn(token, runner)
        self.assertNotIn('source=ollama_models', runner)
        for name in ['tests/benchmark.py', 'tests/test_gpu.py']:
            self.assertIn('127.0.0.1:11435', file(name))
            self.assertNotIn('127.0.0.1:11434', file(name))

    def test_thinking_response_logic(self):
        spec = importlib.util.spec_from_file_location('gpu', ROOT / 'tests/test_gpu.py')
        gpu = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gpu)
        gpu.validate_generation({'done': True, 'eval_count': 128, 'eval_duration': 1, 'response': '', 'thinking': 'Thoughts'})
        with self.assertRaises(RuntimeError): gpu.validate_generation({'done': True, 'eval_count': 0, 'eval_duration': 1, 'response': '', 'thinking': ''})

    def test_benchmark_is_explicit(self):
        src = file('tests/benchmark.py')
        for token in ("'think': False", "'100% GPU'", "'comparable': False", "'done_reason'", "'OLLAMA_KV_CACHE_TYPE'"):
            self.assertIn(token, src)

    def test_benchmark_keeps_actual_token_counts(self):
        src = file('tests/benchmark.py')
        for token in ("'generated_tokens': count", "'full_length':", "'early_stop':", "count > predict", "'Write 1000 numbered entries", "'length', 'stop'"):
            self.assertIn(token, src)

if __name__ == '__main__': unittest.main()
