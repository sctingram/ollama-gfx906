#!/usr/bin/env python3
"""Offline safety, layout and lock invariants (no Docker, GPU or network)."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def text(path):
    return (ROOT / path).read_text()


def lock():
    values = {}
    for line in text('versions.lock').splitlines():
        if line and not line.startswith('#'):
            key, _, value = line.partition('=')
            values[key] = value
    return values


class Isolation(unittest.TestCase):
    def test_run_script(self):
        script = text('scripts/run-experimental.sh')
        self.assertIn('container=ollama-gfx906-test', script)
        self.assertIn('volume=ollama_gfx906_models', script)
        self.assertIn('port=11435', script)
        self.assertIn('-p "127.0.0.1:${port}:11434"', script)
        self.assertIn('--pull never', script)
        self.assertIn('--restart=no', script)
        self.assertNotIn('source=ollama_models', script)
        self.assertNotRegex(script, r'\bdocker\s+(?:rm|stop|restart|update|kill|volume\s+rm)\b')

    def test_compose(self):
        compose = text('compose.yaml')
        self.assertIn('container_name: ollama-gfx906-test', compose)
        self.assertIn("'127.0.0.1:11435:11434'", compose)
        self.assertIn('name: ollama_gfx906_models', compose)
        self.assertIn('pull_policy: never', compose)
        self.assertNotRegex(compose, r'ollama_models\b|ollama-mi50|:11434\'?$')

    def test_live_tests_never_target_stable(self):
        for path in ('tests/test_gpu.py', 'tests/benchmark.py'):
            src = text(path)
            self.assertIn('127.0.0.1:11435', src)
            self.assertNotRegex(src, r'127\.0\.0\.1:11434|localhost:11434')

    def test_build_refuses_reference_tags(self):
        build = text('scripts/build.sh')
        for word in ('xxdoman', 'ollama/ollama', 'ollama-mi50'):
            self.assertIn(word, build)


class Layout(unittest.TestCase):
    def test_runner_dir_matches_llm_library(self):
        dockerfile = text('Dockerfile')
        self.assertIn('OLLAMA_LLM_LIBRARY=rocm_v7_2', dockerfile)
        self.assertIn('/export/lib/ollama/rocm_v7_2/ /usr/lib/ollama/rocm_v7_2/', dockerfile)
        # Ollama skips runner dirs whose name differs from OLLAMA_LLM_LIBRARY.
        self.assertNotRegex(dockerfile, r'OLLAMA_LLM_LIBRARY=rocm\b(?!_v7_2)')
        self.assertNotIn('/usr/lib/ollama/rocm/', dockerfile)

    def test_backend_is_source_built(self):
        dockerfile = text('Dockerfile')
        self.assertNotRegex(dockerfile, r'COPY --from=official\S* /usr/lib/ollama/rocm')
        self.assertIn('-exec rm -rf {} +', dockerfile)  # official GPU dirs dropped
        build = text('scripts/build-hip.sh')
        self.assertIn('--preset rocm_v7_2_user_arch', build)
        self.assertIn('--target ggml-hip', build)
        self.assertIn('FETCHCONTENT_SOURCE_DIR_LLAMA_CPP', build)
        self.assertIn('--component llama-server', build)

    def test_gfx906_tensile_files_kept(self):
        build = text('scripts/build-hip.sh')
        self.assertIn("! -name '*gfx906*' -delete", build)
        self.assertNotRegex(text('Dockerfile'), r'rm .*gfx90\[06\]')

    def test_runtime_settings(self):
        dockerfile = text('Dockerfile')
        for setting in ('OLLAMA_FLASH_ATTENTION=1', 'OLLAMA_KV_CACHE_TYPE=q4_0',
                        'OLLAMA_CONTEXT_LENGTH=262144', 'OLLAMA_NUM_PARALLEL=1'):
            self.assertIn(setting, dockerfile)
        self.assertIn('validate-image --static', dockerfile)


class Locks(unittest.TestCase):
    def test_lock_values(self):
        values = lock()
        self.assertEqual(values['OLLAMA_VERSION'], '0.40.21')
        self.assertEqual(values['OLLAMA_TAG'], 'v' + values['OLLAMA_VERSION'])
        self.assertEqual(values['ROCM_VERSION'], '7.2.1')
        self.assertEqual(values['AMDGPU_TARGETS'], 'gfx906')
        for key in ('OLLAMA_COMMIT', 'LLAMA_CPP_COMMIT'):
            self.assertRegex(values[key], r'^[0-9a-f]{40}$')
        self.assertIn(':' + values['ROCM_VERSION'] + '-complete', values['BUILDER_IMAGE'])
        self.assertIn(':' + values['OLLAMA_VERSION'], values['OFFICIAL_IMAGE'])
        for key in ('OFFICIAL_IMAGE', 'BUILDER_IMAGE', 'RUNTIME_IMAGE'):
            self.assertRegex(values[key], r'^[\w./-]+:[\w.-]+(@sha256:[0-9a-f]{64})?$')
        for key in ('CMAKE_SHA256', 'NINJA_SHA256'):
            self.assertRegex(values[key], r'^([0-9a-f]{64})?$')

    def test_every_build_arg_is_passed(self):
        args = set(re.findall(r'^ARG (\w+)', text('Dockerfile'), re.M))
        passed = set(re.findall(r'--build-arg "(\w+)=', text('scripts/build.sh')))
        self.assertEqual(args, passed)
        self.assertTrue(args - {'BUILD_JOBS'} <= set(lock()))


class Baseline(unittest.TestCase):
    def test_reference_numbers(self):
        baseline = json.loads(text('tests/baseline.json'))
        self.assertEqual(baseline['stable_port'], 11434)
        self.assertEqual(len(baseline['generation_tps']), 3)
        warmed = sum(baseline['generation_tps'][1:]) / 2
        self.assertTrue(54.40 < warmed < 54.42)


if __name__ == '__main__':
    unittest.main()
