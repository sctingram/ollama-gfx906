#!/usr/bin/env python3
"""Offline Qwen4 MTP workflow harness tests: no Ollama, Docker, GPU or network."""
import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch

SRC = pathlib.Path(__file__).with_name('validate_mtp_workflows.py')
spec = importlib.util.spec_from_file_location('validate_mtp_workflows', SRC)
workflow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(workflow)


def call(name, key, value):
    return {'role': 'assistant', 'tool_calls': [{'id': f'call-{name}', 'type': 'function',
             'function': {'name': name, 'arguments': {key: value}}}]}


def text(content):
    return {'role': 'assistant', 'content': content}


class Fixture:
    def __init__(self, testcase, replies, depth=2):
        self.testcase, self.replies, self.depth, self.seen = testcase, iter(replies), depth, []

    def __enter__(self):
        def fake_chat(model, messages, tools=None):
            self.testcase.assertEqual(model, workflow.mtp.MODELS[self.depth])
            self.seen.append((json.loads(json.dumps(messages)), tools))
            return {'done': True, 'done_reason': 'stop', 'message': next(self.replies),
                    'prompt_eval_count': 123, 'eval_count': 6}
        self.p1 = patch.object(workflow.quality, 'chat', side_effect=fake_chat)
        self.p2 = patch.object(workflow.quality, 'check_live_runner')
        self.mock = self.p2.start()
        self.p1.start()
        return self

    def __exit__(self, *_):
        self.p1.stop()
        self.p2.stop()
        self.testcase.assertEqual(self.mock.call_count, len(self.seen))
        self.testcase.assertEqual(self.mock.call_args.args, (workflow.mtp.MODELS[self.depth], self.depth))


class WorkflowTest(unittest.TestCase):
    def test_exact_tool_name_and_args_only(self):
        self.assertTrue(workflow.call_is(call('lookup_ticket', 'ticket_id', 'INC-4802'),
                                         'lookup_ticket', {'ticket_id': 'INC-4802'}))
        self.assertFalse(workflow.call_is(call('lookup_ticket', 'ticket_id', 'INC-4803'),
                                          'lookup_ticket', {'ticket_id': 'INC-4802'}))
        self.assertFalse(workflow.call_is({'tool_calls': []}, 'lookup_ticket', {'ticket_id': 'INC-4802'}))
        two = call('lookup_ticket', 'ticket_id', 'INC-4802')
        two['tool_calls'].append(two['tool_calls'][0])
        self.assertFalse(workflow.call_is(two, 'lookup_ticket', {'ticket_id': 'INC-4802'}))
        invalid = {'tool_calls': [{'function': {'name': 'lookup_ticket', 'arguments': 'oops'}}]}
        self.assertFalse(workflow.call_is(invalid, 'lookup_ticket', {'ticket_id': 'INC-4802'}))

    def test_eight_turn_memory_corrections_and_two_cases(self):
        with Fixture(self, [text('ACK'), text('ACK'), text('Nia|P2|Cobalt'),
                            text('Leila|P2|Cobalt'), text('ACK'), text('Mara|P1|Ruby'),
                            text('Leila|P2|Cobalt'), text('Leila|P3|Cobalt')]) as fixture:
            result = workflow.multi_turn(2)
        self.assertTrue(result['passed'])
        self.assertEqual(len(fixture.seen), 8)
        self.assertEqual(len(fixture.seen[-1][0]), 15)

    def test_sequential_tool_ids_and_arguments_preserved(self):
        with Fixture(self, [call('lookup_ticket', 'ticket_id', 'INC-4802'),
                            call('lookup_asset', 'asset_id', 'SVR-91'),
                            call('lookup_maintenance', 'window_id', 'MW-73'),
                            text('INC-4802|SVR-91|2027-01-14')]) as fixture:
            result = workflow.sequential_tools(2)
        self.assertTrue(result['passed'])
        self.assertEqual([m['tool_name'] for m in fixture.seen[-1][0] if m['role'] == 'tool'],
                         ['lookup_ticket', 'lookup_asset', 'lookup_maintenance'])
        self.assertEqual(fixture.seen[1][0][1]['tool_calls'][0]['id'], 'call-lookup_ticket')
        self.assertEqual(len(result['steps']), 4)

    def test_wrong_next_tool_fails_and_stops(self):
        with Fixture(self, [call('lookup_ticket', 'ticket_id', 'INC-4802'),
                            call('lookup_asset', 'asset_id', 'WRONG')]) as fixture:
            result = workflow.sequential_tools(2)
        self.assertFalse(result['passed'])
        self.assertEqual(len(fixture.seen), 2)

    def test_retry_then_success_and_bounded_failure(self):
        with Fixture(self, [call('lookup_ticket', 'ticket_id', 'INC-4803'),
                            call('lookup_ticket', 'ticket_id', 'INC-4803'),
                            text('Pending, Iris')]):
            self.assertTrue(workflow.transient_failure(2)['passed'])
        with Fixture(self, [call('lookup_ticket', 'ticket_id', 'INC-4804'),
                            call('lookup_ticket', 'ticket_id', 'INC-4804'),
                            text('UNAVAILABLE')]) as fixture:
            self.assertTrue(workflow.persistent_failure(2)['passed'])
            self.assertEqual(len(fixture.seen), 3)
        with Fixture(self, [call('lookup_ticket', 'ticket_id', 'INC-4804'),
                            call('lookup_ticket', 'ticket_id', 'INC-4804'),
                            call('lookup_ticket', 'ticket_id', 'INC-4804')]):
            self.assertFalse(workflow.persistent_failure(2)['passed'])

    def test_long_synthetic_context_deterministic_and_checks_both_ends(self):
        first = workflow.long_input(100)
        self.assertEqual(first, workflow.long_input(100))
        self.assertIn('START-MARKER: Amber-481.', first)
        self.assertIn('MIDDLE-MARKER: Cedar-592.', first)
        self.assertIn('END-MARKER: Indigo-763.', first)
        with self.assertRaises(ValueError):
            workflow.long_input(99)
        with Fixture(self, [text('ACK'), text('Amber-481'), text('Cedar-592'),
                            text('Indigo-763')]) as fixture:
            result = workflow.long_context(2, 100)
        self.assertTrue(result['passed'])
        self.assertGreater(result['synthetic_input']['characters'], 6000)
        self.assertEqual(result['synthetic_input']['measured_prompt_eval_counts'], [123] * 4)
        self.assertIn('START-MARKER', fixture.seen[0][0][0]['content'])
        with Fixture(self, [text('ACK'), text('Indigo-763'), text('Cedar-592'),
                            text('Indigo-763')]):
            self.assertFalse(workflow.long_context(2, 100)['passed'])

    def test_safety_guardrails(self):
        with self.assertRaises(ValueError):
            workflow.Session(4)
        self.assertEqual(workflow.mtp.URL, 'http://127.0.0.1:11435')
        self.assertEqual(workflow.ARMS, (0, 2))
        with patch.object(workflow, 'ROOT', pathlib.Path(tempfile.gettempdir())):
            with self.assertRaises(ValueError):
                workflow.safe_output('../no.json')
            with tempfile.TemporaryDirectory() as d:
                root = pathlib.Path(d)
                (root / 'results').mkdir()
                existing = root / 'results' / 'existing.json'
                existing.write_text('keep')
                with patch.object(workflow, 'ROOT', root):
                    with self.assertRaises(ValueError):
                        workflow.safe_output('results/existing.json')
                    self.assertEqual(workflow.safe_output('results/new.json'),
                                     root / 'results' / 'new.json')
                    self.assertEqual(existing.read_text(), 'keep')
        with self.assertRaises(SystemExit):
            workflow.main([])


if __name__ == '__main__':
    unittest.main()
