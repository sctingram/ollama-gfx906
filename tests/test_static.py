#!/usr/bin/env python3
"""Offline safety and packaging invariants (no Docker or GPU required)."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def text(path):
    return (ROOT / path).read_text()


class PackageSafety(unittest.TestCase):
    def test_dedicated_container(self):
        script = text('scripts/run-experimental.sh')
        self.assertIn('container=ollama-gfx906-test', script)
        self.assertIn('volume=ollama_gfx906_models', script)
        self.assertIn('port=11435', script)
        self.assertIn('127.0.0.1:${port}:11434', script)
        self.assertNotIn('source=ollama_models,', script)
        self.assertNotRegex(script, r'\bdocker\s+(?:rm|stop|restart|update)\b')

    def test_no_stable_name_or_volume_in_compose(self):
        compose = text('compose.yaml')
        self.assertNotIn('container_name: ollama-mi50', compose)
        self.assertNotIn('ollama_models', compose)
        self.assertIn('127.0.0.1:11435:11434', compose)

    def test_no_prebuilt_hip_import(self):
        dockerfile = text('Dockerfile')
        self.assertIn('COPY --from=hip-builder', dockerfile)
        self.assertNotIn('COPY --from=official /usr/lib/ollama/rocm/libggml-hip.so', dockerfile)
        self.assertIn('ROCBLAS_TENSILE_LIBPATH', dockerfile)
        self.assertIn('COPY --from=rocblas-builder', dockerfile)
        self.assertIn('HSA_OVERRIDE_GFX_VERSION=9.0.6', dockerfile)

    def test_build_source_pinning(self):
        dockerfile = text('Dockerfile')
        for var in ('OLLAMA_COMMIT', 'ROCBLAS_COMMIT', 'ROCM_IMAGE', 'OFFICIAL_IMAGE'):
            self.assertIn(var, dockerfile)
        self.assertIn('CMAKE_HIP_ARCHITECTURES=gfx906', text('scripts/build-hip.sh'))
        self.assertIn('-a gfx906', text('scripts/build-rocblas.sh'))

    def test_canonical_baseline(self):
        import json
        baseline = json.loads(text('tests/baseline.json'))
        self.assertEqual(baseline['stable_port'], 11434)
        self.assertEqual(len(baseline['generation_tps']), 3)
        warmed = sum(baseline['generation_tps'][1:])/2
        self.assertTrue(54.40 < warmed < 54.42)


if __name__ == '__main__':
    unittest.main()
