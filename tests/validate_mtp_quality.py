#!/usr/bin/env python3
"""Experimental-only Qwen4 answer-quality and tool-call smoke test (MI50 host).

Never contacts port 11434, production Ollama, or Hermes. Requires an explicit
idle-GPU acknowledgement. Makes requests only to the preflight-verified test
server and records responses for later manual quality review. No tool executes.
"""
import argparse
import datetime as dt
import json
import pathlib
import sys

import benchmark_mtp as mtp

ROOT = pathlib.Path(__file__).resolve().parent.parent

CASES = (
    ('instruction', 'Reply with exactly the word ready in lowercase and nothing else.', 'ready'),
    ('arithmetic', 'Calculate 19 multiplied by 23. Reply with digits only.', '437'),
    ('grounding', 'Case ACME-731 has priority P2 and is assigned to Marisol. '
     'Who is assigned to case ACME-731? Reply with just the name.', 'Marisol'),
)
TOOLS = [{'type': 'function', 'function': {'name': 'lookup_ticket',
          'description': 'Look up a support ticket by its exact ticket identifier',
          'parameters': {'type': 'object', 'properties': {
              'ticket_id': {'type': 'string', 'description': 'Exact ticket identifier'}},
              'required': ['ticket_id'], 'additionalProperties': False}}}]


def tool_calls(message):
    return (message or {}).get('tool_calls') or []


def get_tool_call(message):
    """Return (name, arguments) for exactly one syntactically valid tool call."""
    calls = tool_calls(message)
    if len(calls) != 1:
        raise ValueError(f'expected one tool call, got {len(calls)}')
    fn = calls[0].get('function') or {}
    args = fn.get('arguments')
    if isinstance(args, str):
        args = json.loads(args)
    if not isinstance(args, dict):
        raise ValueError('tool arguments must be an object')
    return fn.get('name'), args


def validate_call(message, name='lookup_ticket', ticket_id='INC-2048'):
    try:
        actual_name, args = get_tool_call(message)
        return actual_name == name and args == {'ticket_id': ticket_id}
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return False


def check_live_runner(model, depth):
    argv = mtp.runner_args()
    mtp.check_runner(depth, argv)
    ps = mtp.docker('exec', mtp.CONTAINER, 'ollama', 'ps')
    if model not in ps or '100% GPU' not in ps:
        raise RuntimeError(f'{model}: model/full GPU offload not confirmed')


def chat(model, messages, tools=None):
    body = {'model': model, 'messages': messages, 'stream': False, 'think': False,
            'keep_alive': '10m', 'options': {'temperature': 0, 'seed': 42, 'num_ctx': 262144,
                                           'num_predict': 256}}
    if tools is not None:
        body['tools'] = tools
    response = mtp.api('/api/chat', body)
    if response.get('done') is not True or not isinstance(response.get('message'), dict):
        raise RuntimeError(f'incomplete /api/chat response from {model}: {response.get("error")}')
    return response


def assess_case(kind, expected, message):
    return not tool_calls(message) and (message.get('content') or '').strip() == expected


def run_one(depth):
    model = mtp.MODELS[depth]
    result = {'depth': depth, 'model': model, 'cases': []}
    for name, prompt, expected in CASES:
        response = chat(model, [{'role': 'user', 'content': prompt}])
        check_live_runner(model, depth)
        result['cases'].append({'case': name, 'passed': assess_case(name, expected, response['message']),
                                'expected': expected, 'actual': response['message'],
                                'done_reason': response.get('done_reason'),
                                'eval_count': response.get('eval_count')})

    # The tool is only declared; no external lookup is run. Confirm name and
    # exact arguments, then simulate a synthetic tool response for one full loop.
    question = 'Look up support ticket INC-2048 using the available tool. Do not guess its status.'
    initial = [{'role': 'user', 'content': question}]
    first = chat(model, initial, TOOLS)
    check_live_runner(model, depth)
    call_ok = validate_call(first['message'])
    result['cases'].append({'case': 'tool_selection', 'passed': call_ok,
                            'expected': {'name': 'lookup_ticket', 'arguments': {'ticket_id': 'INC-2048'}},
                            'actual': first['message']})
    if call_ok:
        synthetic = json.dumps({'ticket_id': 'INC-2048', 'status': 'open', 'owner': 'Sam'})
        messages = initial + [first['message'], {'role': 'tool', 'content': synthetic}]
        followup = chat(model, messages, TOOLS)
        check_live_runner(model, depth)
        reply = (followup['message'].get('content') or '').lower()
        result['cases'].append({'case': 'tool_result',
                                'passed': not tool_calls(followup['message']) and 'open' in reply and 'sam' in reply,
                                'expected': 'answer reflects synthetic open status and Sam owner without another tool call',
                                'actual': followup['message']})
    else:
        result['cases'].append({'case': 'tool_result', 'passed': False,
                                'expected': 'skipped because tool selection failed', 'actual': None,
                                'skipped': True})

    no_tool = chat(model, [{'role': 'user', 'content': 'No lookup is needed. Say exactly READY.'}], TOOLS)
    check_live_runner(model, depth)
    result['cases'].append({'case': 'tool_abstain',
                            'passed': not tool_calls(no_tool['message']) and
                                      (no_tool['message'].get('content') or '').strip() == 'READY',
                            'expected': 'READY, no tool calls', 'actual': no_tool['message']})
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--confirm-production-idle', action='store_true',
                   help='required: operator has independently verified the shared GPU is idle')
    p.add_argument('--output', default='results/qwen4-mtp-quality.json')
    args = p.parse_args()
    if not args.confirm_production_idle:
        p.error('check production is idle first; then pass --confirm-production-idle')
    dest = (ROOT / args.output).resolve()
    if not dest.is_relative_to((ROOT / 'results').resolve()):
        p.error('output must remain under results/')
    if dest.exists():
        p.error(f'refusing to overwrite existing file: {dest}')
    pre = mtp.preflight()
    spec = mtp.inspect_variants(mtp.BASE)
    results = []
    for depth in (0, 2):
        if results:
            mtp.unload(results[-1]['model'])  # experimental alias only
        results.append(run_one(depth))
    mtp.unload(mtp.MODELS[2])  # experimental alias only
    report = {'timestamp_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'hardware_validation': True, 'experimental_endpoint': mtp.URL,
              'production_touched': False, 'preflight': pre, 'model_spec': spec,
              'temperature': 0, 'seed': 42, 'num_ctx': 262144, 'num_predict': 256,
              'results': results, 'all_passed': all(c['passed'] for r in results for c in r['cases']),
              'notes': 'Synthetic smoke cases only. Exact outputs are strict; failures need manual review. '
                       'Does not validate Hermes integration or real ticket access.'}
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'result': str(dest), 'all_passed': report['all_passed'],
                      'cases': {str(r['depth']): {c['case']: c['passed'] for c in r['cases']}
                                for r in results}}, indent=2))
    if not report['all_passed']:
        sys.exit(1)


if __name__ == '__main__':
    main()
