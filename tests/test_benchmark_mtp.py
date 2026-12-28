#!/usr/bin/env python3
"""Offline safety and validation checks for benchmark_mtp.py (no MI50 required)."""
import importlib.util
import pathlib
import unittest
from unittest.mock import patch

SRC = pathlib.Path(__file__).with_name('benchmark_mtp.py')
spec = importlib.util.spec_from_file_location('benchmark_mtp', SRC)
mtp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mtp)


class MTPTest(unittest.TestCase):
    def test_runner_depth(self):
        mtp.check_runner(0, 'llama-server --model /models/model.gguf --port 49152')
        mtp.check_runner(2, 'llama-server --model /models/model.gguf --spec-type draft-mtp --spec-draft-n-max 2')
        mtp.check_runner(4, 'llama-server --model /models/model.gguf --spec-type draft-mtp --spec-draft-n-max 4')
        with self.assertRaises(RuntimeError):
            mtp.check_runner(0, 'llama-server --spec-type draft-mtp --spec-draft-n-max 2')
        with self.assertRaises(RuntimeError):
            mtp.check_runner(2, 'llama-server --model /models/model.gguf')
        with self.assertRaises(RuntimeError):
            mtp.check_runner(4, 'llama-server --spec-type draft-mtp --spec-draft-n-max 2')

    def test_preflight_rejects_production_volume(self):
        container = [{'State': {'Running': True}, 'NetworkSettings': {'Ports': {'11434/tcp': [
            {'HostIp': '127.0.0.1', 'HostPort': '11435'}]}},
            'Mounts': [{'Name': 'ollama_models', 'Destination': '/models'}], 'Config': {'Env': []}}]
        with patch.object(mtp, 'docker', return_value=__import__('json').dumps(container)):
            with self.assertRaisesRegex(RuntimeError, 'experimental model volume'):
                mtp.preflight()

    def test_preflight_rejects_wrong_port(self):
        container = [{'State': {'Running': True}, 'NetworkSettings': {'Ports': {'11434/tcp': [
            {'HostIp': '0.0.0.0', 'HostPort': '11434'}]}},
            'Mounts': [{'Name': 'ollama_gfx906_models', 'Destination': '/models'}], 'Config': {'Env': []}}]
        with patch.object(mtp, 'docker', return_value=__import__('json').dumps(container)):
            with self.assertRaisesRegex(RuntimeError, 'not bound to 127.0.0.1:11435'):
                mtp.preflight()

    def test_preflight_rejects_mismatched_settings(self):
        container = [{'State': {'Running': True}, 'NetworkSettings': {'Ports': {'11434/tcp': [
            {'HostIp': '127.0.0.1', 'HostPort': '11435'}]}},
            'Mounts': [{'Name': 'ollama_gfx906_models', 'Destination': '/models'}],
            'Config': {'Env': ['OLLAMA_KV_CACHE_TYPE=q8_0', 'OLLAMA_FLASH_ATTENTION=1', 'OLLAMA_NUM_PARALLEL=1']}}]
        with patch.object(mtp, 'docker', return_value=__import__('json').dumps(container)), \
             patch.object(mtp, 'api', return_value={'version': '0.40.26'}), \
             patch.object(mtp, 'locked_version', return_value='0.40.26'):
            with self.assertRaisesRegex(RuntimeError, 'OLLAMA_KV_CACHE_TYPE'):
                mtp.preflight()

    def test_prepare_refuses_overwrite(self):
        with patch.object(mtp, 'tags', return_value={mtp.BASE: {}, mtp.MODELS[2]: {}}), \
             patch.object(mtp, 'api') as mocked:
            with self.assertRaisesRegex(RuntimeError, 'refusing to overwrite'):
                mtp.prepare(mtp.BASE)
            mocked.assert_not_called()


if __name__ == '__main__':
    unittest.main()
