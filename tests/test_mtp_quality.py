#!/usr/bin/env python3
"""Offline quality-harness tests; no network or GPU required."""
import importlib.util
import pathlib
import unittest
from unittest.mock import patch

SRC = pathlib.Path(__file__).with_name('validate_mtp_quality.py')
spec = importlib.util.spec_from_file_location('validate_mtp_quality', SRC)
quality = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quality)


class QualityTest(unittest.TestCase):
    def test_valid_tool_call_with_object_arguments(self):
        message = {'tool_calls': [{'function': {'name': 'lookup_ticket',
                   'arguments': {'ticket_id': 'INC-2048'}}}]}
        self.assertTrue(quality.validate_call(message))

    def test_valid_tool_call_with_json_string_arguments(self):
        message = {'tool_calls': [{'function': {'name': 'lookup_ticket',
                   'arguments': '{"ticket_id": "INC-2048"}'}}]}
        self.assertTrue(quality.validate_call(message))

    def test_invalid_tool_calls_rejected(self):
        wrong = [None, {}, {'tool_calls': []},
                 {'tool_calls': [{'function': {'name': 'lookup_ticket', 'arguments': {'ticket_id': 'INC-55'}}}]},
                 {'tool_calls': [{'function': {'name': 'other', 'arguments': {'ticket_id': 'INC-2048'}}}]},
                 {'tool_calls': [{'function': {'name': 'lookup_ticket', 'arguments': '{bad'}}]},
                 {'tool_calls': [{'function': {'name': 'lookup_ticket', 'arguments': {}}},
                                 {'function': {'name': 'lookup_ticket', 'arguments': {'ticket_id': 'INC-2048'}}}]}]
        for row in wrong:
            with self.subTest(row=row):
                self.assertFalse(quality.validate_call(row))

    def test_text_quality_case_is_exact(self):
        self.assertTrue(quality.assess_case('arithmetic', '437', {'content': '437'}))
        self.assertFalse(quality.assess_case('arithmetic', '437', {'content': '438'}))
        self.assertFalse(quality.assess_case('arithmetic', '437', {'content': '437',
                         'tool_calls': [{'function': {'name': 'lookup_ticket', 'arguments': {}}}]}))

    def test_chat_is_only_experimental_and_passes_tools(self):
        with patch.object(quality.mtp, 'api', return_value={'done': True, 'message': {'content': 'ok'}}) as api:
            quality.chat('qwen4-mtp-2:experiment', [{'role': 'user', 'content': 'ping'}], quality.TOOLS)
            self.assertEqual(api.call_args.args[0], '/api/chat')
            payload = api.call_args.args[1]
            self.assertEqual(quality.mtp.URL, 'http://127.0.0.1:11435')
            self.assertEqual(payload['model'], 'qwen4-mtp-2:experiment')
            self.assertFalse(payload['think'])
            self.assertEqual(payload['tools'], quality.TOOLS)

    def test_runner_checks_arm(self):
        with patch.object(quality.mtp, 'runner_args', return_value='llama-server --model /models/model.gguf --spec-type draft-mtp --spec-draft-n-max 2'), \
             patch.object(quality.mtp, 'docker', return_value='qwen4-mtp-2:experiment 100% GPU'):
            quality.check_live_runner('qwen4-mtp-2:experiment', 2)
            with self.assertRaises(RuntimeError):
                quality.check_live_runner('qwen4-mtp-0:experiment', 0)


if __name__ == '__main__':
    unittest.main()
