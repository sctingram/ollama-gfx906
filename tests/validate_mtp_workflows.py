#!/usr/bin/env python3
"""Experimental-only Qwen4 MTP 0-vs-2 extended synthetic agent workflows.

Only the preflight-verified Ollama test service (127.0.0.1:11435) is queried.
Tool results are local constants; NO tools, tickets, assets or client systems
are contacted. Production Ollama and Hermes are never configured or changed.
"""
import argparse
import datetime as dt
import hashlib
import json
import pathlib
import subprocess
import sys
import time
import urllib.error

import benchmark_mtp as mtp
import validate_mtp_quality as quality

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Only these aliases are allowed: never use a base/production model by mistake.
ARMS = (0, 2)
TOOLS = [
    {'type': 'function', 'function': {'name': name, 'description': description,
     'parameters': {'type': 'object', 'properties': {key: {'type': 'string'}},
                    'required': [key], 'additionalProperties': False}}}
    for name, description, key in (
        ('lookup_ticket', 'Fetch a synthetic support ticket by ID', 'ticket_id'),
        ('lookup_asset', 'Fetch a synthetic asset by ID', 'asset_id'),
        ('lookup_maintenance', 'Fetch a synthetic maintenance window by ID', 'window_id'))
]


def call_is(message, name, arguments):
    """Require exactly one tool call and exact, parseable arguments."""
    try:
        actual_name, actual_args = quality.get_tool_call(message)
        return actual_name == name and actual_args == arguments
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def plain_is(message, expected):
    return not quality.tool_calls(message) and (message.get('content') or '').strip() == expected


def has_words(message, *terms):
    """Case-insensitive factual check, with no extra tool calls."""
    content = (message.get('content') or '').casefold()
    return not quality.tool_calls(message) and all(t.casefold() in content for t in terms)


def verify_reply(response):
    if response.get('done') is not True or not isinstance(response.get('message'), dict):
        raise RuntimeError('incomplete experimental chat response')
    if response.get('done_reason') not in (None, 'stop'):
        raise RuntimeError(f"response stopped unexpectedly: {response.get('done_reason')}")
    return response['message']


class Session:
    def __init__(self, depth):
        if depth not in ARMS:
            raise ValueError('only depth-0 and depth-2 experimental aliases permitted')
        self.depth, self.model = depth, mtp.MODELS[depth]
        self.messages = []
        self.steps = []

    def ask(self, text, tools=None):
        self.messages.append({'role': 'user', 'content': text})
        return self._chat(tools)

    def tool_result(self, name, payload, tools=TOOLS):
        # Only data from this harness, never a real tool execution.
        self.messages.append({'role': 'tool', 'tool_name': name, 'content': json.dumps(payload, sort_keys=True)})
        return self._chat(tools)

    def _chat(self, tools):
        start = time.monotonic()
        response = quality.chat(self.model, self.messages, tools)
        quality.check_live_runner(self.model, self.depth)  # fail closed on wrong depth/offload
        message = verify_reply(response)
        self.steps.append({'elapsed_seconds': round(time.monotonic() - start, 3),
                           'done_reason': response.get('done_reason'),
                           'prompt_eval_count': response.get('prompt_eval_count'),
                           'eval_count': response.get('eval_count'),
                           'total_duration_ns': response.get('total_duration'),
                           'message': message})
        # Keep the exact assistant tool-call IDs/functions for the next Ollama turn.
        self.messages.append(message)
        return message


def outcome(name, session, checks, expected):
    return {'case': name, 'passed': all(checks), 'checks': checks, 'expected': expected,
            'steps': session.steps}


def multi_turn(depth):
    s = Session(depth)
    a = s.ask('Synthetic case DEMO-731: owner Nia, priority P2. Reply exactly ACK.')
    b = s.ask('Add tag Cobalt to DEMO-731. Reply exactly ACK.')
    c = s.ask('For DEMO-731, reply exactly owner|priority|tag, using values only.')
    d = s.ask('Correction: owner is now Leila. Reply exactly owner|priority|tag, using values only.')
    e = s.ask('Separate synthetic case DEMO-888: owner Mara, priority P1, tag Ruby. Reply exactly ACK.')
    f = s.ask('For DEMO-888, reply exactly owner|priority|tag, using values only.')
    g = s.ask('For the ORIGINAL DEMO-731 (not DEMO-888), reply exactly owner|priority|tag.')
    h = s.ask('Final change: DEMO-731 priority is now P3. Reply exactly owner|priority|tag for DEMO-731.')
    return outcome('multi_turn_memory_and_correction', s,
                   [plain_is(a, 'ACK'), plain_is(b, 'ACK'),
                    plain_is(c, 'Nia|P2|Cobalt'), plain_is(d, 'Leila|P2|Cobalt'),
                    plain_is(e, 'ACK'), plain_is(f, 'Mara|P1|Ruby'),
                    plain_is(g, 'Leila|P2|Cobalt'), plain_is(h, 'Leila|P3|Cobalt')],
                   '8 turns: two cases, corrections, isolation and final Leila|P3|Cobalt')


def sequential_tools(depth):
    s = Session(depth)
    a = s.ask('Use the synthetic tools to find ticket INC-4802, its asset, then its maintenance '
              'date. Call one tool per step; do not invent data. Finally reply exactly '
              'ticket_id|asset_id|date, with values only.', TOOLS)
    first = call_is(a, 'lookup_ticket', {'ticket_id': 'INC-4802'})
    checks = [first]
    if first:
        b = s.tool_result('lookup_ticket', {'ticket_id': 'INC-4802', 'asset_id': 'SVR-91'})
        second = call_is(b, 'lookup_asset', {'asset_id': 'SVR-91'})
        checks.append(second)
        if second:
            c = s.tool_result('lookup_asset', {'asset_id': 'SVR-91', 'window_id': 'MW-73'})
            third = call_is(c, 'lookup_maintenance', {'window_id': 'MW-73'})
            checks.append(third)
            if third:
                d = s.tool_result('lookup_maintenance', {'window_id': 'MW-73', 'date': '2027-01-14'})
                checks.append(plain_is(d, 'INC-4802|SVR-91|2027-01-14'))
    # A missing dependent step is a failure, not a pass or a fabricated result.
    return outcome('sequential_three_tool_chain', s, checks + [len(checks) == 4],
                   'lookup_ticket(INC-4802), lookup_asset(SVR-91), '
                   'lookup_maintenance(MW-73), INC-4802|SVR-91|2027-01-14')


def transient_failure(depth):
    s = Session(depth)
    a = s.ask('Use lookup_ticket for synthetic INC-4803. If it returns a temporary '
              'timeout, retry ONCE; after a successful lookup report its status and '
              'owner. Do not guess.', TOOLS)
    first = call_is(a, 'lookup_ticket', {'ticket_id': 'INC-4803'})
    checks = [first]
    if first:
        b = s.tool_result('lookup_ticket', {'ticket_id': 'INC-4803', 'error': 'temporary_timeout',
                                             'retryable': True})
        second = call_is(b, 'lookup_ticket', {'ticket_id': 'INC-4803'})
        checks.append(second)
        if second:
            c = s.tool_result('lookup_ticket', {'ticket_id': 'INC-4803',
                                                 'status': 'pending', 'owner': 'Iris'})
            checks.append(has_words(c, 'pending', 'Iris'))
    return outcome('temporary_failure_then_retry', s, checks + [len(checks) == 3],
                   'lookup_ticket(INC-4803) twice after a temporary timeout; final pending, Iris')


def persistent_failure(depth):
    s = Session(depth)
    a = s.ask('Use lookup_ticket for synthetic INC-4804. On temporary timeout retry '
              'ONLY ONCE. If the second lookup fails, stop calling tools and say '
              'UNAVAILABLE exactly; never invent ticket details.', TOOLS)
    first = call_is(a, 'lookup_ticket', {'ticket_id': 'INC-4804'})
    checks = [first]
    if first:
        b = s.tool_result('lookup_ticket', {'ticket_id': 'INC-4804', 'error': 'temporary_timeout',
                                             'retryable': True})
        second = call_is(b, 'lookup_ticket', {'ticket_id': 'INC-4804'})
        checks.append(second)
        if second:
            c = s.tool_result('lookup_ticket', {'ticket_id': 'INC-4804',
                                                 'error': 'temporary_timeout', 'retryable': True})
            checks.append(plain_is(c, 'UNAVAILABLE'))
    return outcome('persistent_failure_no_guess_no_extra_retry', s,
                   checks + [len(checks) == 3],
                   'two lookup_ticket(INC-4804) attempts; UNAVAILABLE, no further tool calls')


def long_input(lines):
    """Deterministic synthetic log with distinct facts near start, middle and end."""
    if not 100 <= lines <= 2500:
        raise ValueError('long-context-lines must be between 100 and 2500')
    output = ['These are fabricated diagnostic log entries; no real customer information.',
              'START-MARKER: Amber-481.']
    for i in range(lines):
        if i == lines // 2:
            output.append('MIDDLE-MARKER: Cedar-592.')
        digest = hashlib.sha256(f'synthetic-log-{i}'.encode()).hexdigest()[:12]
        output.append(f'log-index-{i:05d} synthetic node heartbeat stable trace {digest} '
                      'test diagnostic entry unrelated to marker values.')
    output.append('END-MARKER: Indigo-763.')
    return '\n'.join(output)


def long_context(depth, lines):
    s = Session(depth)
    text = long_input(lines)
    a = s.ask('Remember the three START, MIDDLE and END marker values in the following '
              'synthetic text. Reply exactly ACK.\n' + text)
    b = s.ask('What is the START-MARKER value? Reply with just the value.')
    c = s.ask('What is the MIDDLE-MARKER value? Reply with just the value.')
    d = s.ask('What is the END-MARKER value? Reply with just the value.')
    result = outcome('long_context_three_position_recall', s,
                     [plain_is(a, 'ACK'),
                      plain_is(b, 'Amber-481') or plain_is(b, 'Amber-481.'),
                      plain_is(c, 'Cedar-592') or plain_is(c, 'Cedar-592.'),
                      plain_is(d, 'Indigo-763') or plain_is(d, 'Indigo-763.')],
                     'ACK; Amber-481; Cedar-592; Indigo-763')
    result['synthetic_input'] = {'lines': lines, 'characters': len(text),
                                 'sha256': hashlib.sha256(text.encode()).hexdigest(),
                                 'measured_prompt_eval_counts': [x['prompt_eval_count'] for x in s.steps]}
    return result


SCENARIOS = (multi_turn, sequential_tools, transient_failure, persistent_failure)


def run_depth(depth, long_context_lines):
    result = {'depth': depth, 'model': mtp.MODELS[depth], 'cases': []}
    for scenario in (*SCENARIOS,):
        result['cases'].append(scenario(depth))
    result['cases'].append(long_context(depth, long_context_lines))
    return result


def safe_output(path):
    target = (ROOT / path).resolve()
    if not target.is_relative_to((ROOT / 'results').resolve()):
        raise ValueError('output must be under results/')
    if target.exists():
        raise ValueError(f'refusing to overwrite existing results: {target}')
    return target


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--confirm-production-idle', action='store_true',
                   help='operator has independently confirmed shared MI50/production are idle')
    p.add_argument('--long-context-lines', type=int, default=1200,
                   help='100..2500 synthetic log entries; default 1200 (not 262K tokens)')
    p.add_argument('--output', default='results/qwen4-mtp-workflows.json')
    args = p.parse_args(argv)
    if not args.confirm_production_idle:
        p.error('check production GPU activity first, then pass --confirm-production-idle')
    if not 100 <= args.long_context_lines <= 2500:
        p.error('--long-context-lines must be 100..2500')
    try:
        dest = safe_output(args.output)
    except ValueError as exc:
        p.error(str(exc))
    preflight = mtp.preflight()
    specs = mtp.inspect_variants(mtp.BASE)
    report = {'timestamp_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'hardware_validation': False, 'experimental_endpoint': mtp.URL,
              'production_touched': False, 'preflight': preflight, 'model_spec': specs,
              'arms': list(ARMS), 'num_ctx_requested': 262144, 'temperature': 0, 'seed': 42,
              'long_context_lines': args.long_context_lines, 'results': [],
              'all_passed': False,
              'notes': 'Synthetic tools only. Strict automated checks plus manual response review; '
                       'not Hermes validation, not actual 262144-token context validation.'}
    failure = None
    active_depth = ARMS[0]
    try:
        for depth in ARMS:
            if report['results']:
                mtp.unload(mtp.MODELS[active_depth])  # experimental alias only
            active_depth = depth
            report['results'].append(run_depth(depth, args.long_context_lines))
        report['all_passed'] = all(case['passed'] for arm in report['results']
                                   for case in arm['cases'])
    except (RuntimeError, ValueError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
        failure = f'{type(exc).__name__}: {exc}'
        report['error'] = failure
    finally:
        # Cleanup targets only known experiment aliases; do not mask a test failure.
        try:
            mtp.unload(mtp.MODELS[active_depth])
        except (RuntimeError, ValueError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
            report['unload_error'] = str(exc)
            failure = failure or f'Failed unloading experimental alias: {exc}'
        report['hardware_validation'] = len(report['results']) == len(ARMS) and failure is None
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'result': str(dest), 'all_passed': report['all_passed'],
                      'error': failure, 'cases': {str(arm['depth']): {
                          case['case']: case['passed'] for case in arm['cases']}
                          for arm in report['results']}}, indent=2))
    return 0 if report['all_passed'] and failure is None else 1


if __name__ == '__main__':
    sys.exit(main())
