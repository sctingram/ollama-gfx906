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

    def test_stock_rocblas_is_not_trusted_for_gfx906(self):
        # Stock ROCm 7.2.1 rocBLAS has no gfx906 Tensile files; build-hip.sh
        # must not require or prune them, and upstream's gfx90[06] rm is absent.
        build = text('scripts/build-hip.sh')
        self.assertNotIn('ROCm rocBLAS has no gfx906 Tensile files', build)
        self.assertNotIn('-delete', build)
        self.assertNotRegex(text('Dockerfile'), r'rm .*gfx90\[06\]')

    def test_rocblas_built_from_locked_source(self):
        dockerfile = text('Dockerfile')
        self.assertIn('FROM toolchain AS rocblas-builder', dockerfile)
        self.assertIn('https://github.com/ROCm/rocm-libraries.git', dockerfile)
        self.assertIn('"${ROCM_LIBRARIES_COMMIT}"', dockerfile)
        self.assertIn('= "${ROCM_LIBRARIES_COMMIT}"', dockerfile)  # HEAD verified
        self.assertIn('= "${MSGPACK_CXX_COMMIT}"', dockerfile)
        self.assertIn('PIP_CONSTRAINT=/work/constraints/tensile-pip.txt', dockerfile)
        self.assertIn('COPY --from=rocblas-builder /opt/rocblas-gfx906/', dockerfile)
        self.assertIn('overlay-rocblas /opt/rocblas-gfx906 /export/lib/ollama/rocm_v7_2', dockerfile)
        self.assertIn('/usr/share/ollama-gfx906/rocblas.sha256', dockerfile)
        # Overlay runs after the HIP install that bundles the stock rocBLAS.
        self.assertLess(dockerfile.index('build-hip /work/ollama'),
                        dockerfile.index('overlay-rocblas /opt/rocblas-gfx906'))

    def test_rocblas_build_options(self):
        script = text('scripts/build-rocblas.sh')
        for opt in ('-DGPU_TARGETS="$targets"', '-DBUILD_WITH_TENSILE=ON',
                    '-DBUILD_WITH_HIPBLASLT=OFF', '-DTensile_LOGIC=asm_full',
                    '-DTensile_LAZY_LIBRARY_LOADING=ON',
                    '-DTensile_SEPARATE_ARCHITECTURES=ON',
                    '-DBUILD_CLIENTS_TESTS=OFF'):
            self.assertIn(opt, script)
        self.assertIn('TensileLibrary_lazy_gfx906.dat', script)
        self.assertIn('rocblas.sha256', script)

    def test_overlay_and_validation_use_manifest(self):
        overlay = text('scripts/overlay-rocblas.sh')
        self.assertIn('librocblas.so.5', overlay)
        self.assertIn('NEEDED', overlay)
        self.assertIn('sha256sum --quiet -c "$manifest"', overlay)
        validate = text('scripts/validate-image.sh')
        self.assertIn('sha256sum --quiet -c "$rocblas_manifest"', validate)
        self.assertIn('TensileLibrary_lazy_gfx906.dat', validate)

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

    def test_rocblas_lock_values(self):
        values = lock()
        self.assertEqual(values['ROCM_LIBRARIES_TAG'], 'rocm-' + values['ROCM_VERSION'])
        for key in ('ROCM_LIBRARIES_COMMIT', 'MSGPACK_CXX_COMMIT'):
            self.assertRegex(values[key], r'^[0-9a-f]{40}$')
        self.assertRegex(values['ROCBLAS_VERSION'], r'^5\.\d+\.\d+$')  # ABI 5
        self.assertRegex(values['ROCBLAS_GPU_TARGETS'], r'^gfx906(:xnack[+-])?$')
        self.assertRegex(values['TENSILE_PYTHON_VERSION'], r'^3\.\d+$')
        # Every lock key passed to the build is checked by resolve-locks.sh.
        resolve = text('scripts/resolve-locks.sh')
        for key in ('ROCM_LIBRARIES_TAG', 'ROCM_LIBRARIES_COMMIT', 'ROCBLAS_VERSION',
                    'MSGPACK_CXX_TAG', 'MSGPACK_CXX_COMMIT'):
            self.assertIn(key, resolve)

    def test_tensile_pip_constraints_are_exact(self):
        pins = [line for line in text('constraints/tensile-pip.txt').splitlines()
                if line.strip() and not line.startswith('#')]
        names = set()
        for line in pins:
            self.assertRegex(line, r'^[A-Za-z0-9_.-]+==[0-9][\w.]*$')
            names.add(line.split('==')[0].lower())
        # shared/tensile/requirements.txt at rocm-7.2.1, plus pip's build backend.
        self.assertTrue({'pyyaml', 'msgpack', 'joblib', 'rich',
                         'setuptools', 'wheel'} <= names)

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
