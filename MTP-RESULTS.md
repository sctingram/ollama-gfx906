# Qwen4 MTP hardware results and release gates (experimental only)

Status: **MI50 throughput and 12/12 initial synthetic quality checks were reported by the operator; extended multi-turn/tool-recovery/long-context MI50 testing and production/Hermes compatibility are not verified.** Keep PR #2 in draft. This is not a production recommendation.

## Test scope and controls

- Host: AMD Instinct MI50 32GB (`gfx906`), Ollama 0.40.26, model `qwen4:35b-a3b` and local experimental depth aliases. The experimental service is `ollama-gfx906-test` at `127.0.0.1:11435`, using `ollama_gfx906_models` (NVMe-backed on the reported host).
- Server: `OLLAMA_KV_CACHE_TYPE=q4_0`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_NUM_PARALLEL=1`. Generation: `think:false`, temperature 0, seed 42, `num_ctx=262144`, 512 or 2,048 requested output tokens.
- The A/B script inspects the *actual* llama-server command line for `--spec-type draft-mtp` and `--spec-draft-n-max` (or absence for depth 0), validates `100% GPU` offload, and requires `done_reason=length` and exact output token count on **every** run. No MTP acceptance rate was captured, and these experiments do not measure long-context prompt ingestion or tool calling.
- Six blocks in forward/reverse order `0,2,4,4,2,0`, three requests per block; the first is excluded from each block's warmed mean. Four warmed requests per depth per experiment. Identical prompts are repeated within blocks, so prompt-prefix caching may affect prompt latency; numbers below measure *generation* throughput (`eval_count * 1e9 / eval_duration`), not end-to-end latency.
- Evidence: three terminal transcripts supplied by the MI50 operator from `results/qwen4-mtp-512.json`, `results/qwen4-mtp-2048.json`, and `results/qwen4-mtp-2048-repeat.json`. Per-request numbers were independently recomputed from 54 pasted rows. The original complete JSON files, full digests, GPU idle status and clock/thermal logs were **not** available in this environment; retain these on the MI50 host and attach only sanitized evidence if needed.

## Warmed generation throughput (tok/s)

| Workload and evidence file | MTP off (0) | Depth 2 | Depth 4 | Depth 2 vs 0 | Depth 4 vs 0 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 512 tokens, `qwen4-mtp-512.json` | 69.2156 | 87.9644 | 59.1687 | +27.0874% | -14.5153% |
| 2,048 tokens, `qwen4-mtp-2048.json` | 67.3559 | 82.7390 | 55.9304 | +22.8385% | -16.9628% |
| 2,048 tokens repeated, `qwen4-mtp-2048-repeat.json` | 67.3960 | 82.8650 | 55.7775 | +22.9524% | -17.2391% |

All 54 reported requests generated the full target 512/2,048 tokens, ended at the length limit, confirmed the correct on/off runner arguments, and reported 100% GPU offload. At 2,048 tokens, the repeat warmed generation-only time is approximately 30.39 s (off) vs 24.71 s (depth 2); this excludes loading, prompt evaluation, queuing and response transmission. The repeat used the same benchmark harness and configuration, not an independently varied environment. It supports repeatability *within this workload*, not generalized workload benefit.

## Why the historical 'MTP-off' number changed

The older `55.9074 tok/s` result was **not a verified MTP-off control**. It came from `tests/benchmark.py` on the base model `qwen4:35b-a3b`, without any explicit `draft_num_predict` option or verification of the llama-server's speculative-decoding flags. The Ollama 0.40.26 source reviewed for this experiment documents a default `draft_num_predict` of **4** for models with supported MTP metadata. The MTP benchmark deliberately creates separate depth aliases and verifies the *live* runner; the depth-0 arm is specifically confirmed not to use MTP.

A compelling (but **not proven**) explanation is that the earlier base-model test automatically used the default **MTP depth 4**, rather than disabling speculation. The historical 2,048-token result of **55.9074** is near the new depth-4 measurements (**55.9304** and **55.7775**), not the verified MTP-off baseline (**67.3559** and **67.3960**). Likewise, the historical 512-token result (**59.3038**) is near the new depth-4 result (**59.1687**), rather than depth 0 (**69.2156**). The historical and MTP-AB experiment use the same 512-token CPU explanation and the corrected 2,048-token long numbered-entry prompt for their respective lengths, as implemented by the two benchmark scripts.

For 2,048 tokens the apparent increase is **11.4886 tok/s (+20.55%)**, comparing the historical 55.9074 to the repeat depth-0 control 67.3960; this is **not** evidence that Ollama or the GPU became faster. Verification requires the historical `qwen4-04026-2048-fixed.json`, historical `/api/show` model parameters, past llama-server args or logs, original digest, and server environment, plus a read-only inspection of the *current base model* runner depth on an idle MI50. Do not modify or test production to establish this. Different background load/thermal state, model artifact and runner configuration cannot otherwise be ruled out.

## Answer-quality and tool-calling check

`tests/validate_mtp_quality.py` provides an **experimental-only** `/api/chat` smoke test for depth 0 and depth 2. It uses the already prepared aliases (no pulls, no create/recreate and no production port) and checks: exact short instructions, arithmetic, supplied-fact recall, structured `lookup_ticket` tool invocation with the exact `INC-2048` argument, response to a **synthetic** tool result (open ticket assigned to Sam), and abstaining from a tool call when unnecessary. It records raw responses and per-case results in `results/qwen4-mtp-quality.json` for manual examination; no external ticket lookup is performed. It requires an operator to verify production idle and pass `--confirm-production-idle`. It confirms live MTP settings and full GPU offload on each request. The MI50 operator subsequently ran the initial quality harness and supplied the full JSON summary: depths 0 and 2 both passed all six synthetic cases (12/12 total), including correct `lookup_ticket(INC-2048)`, synthetic tool result and abstention. This is operator-provided evidence, not an independently repeated run, and it does not establish real MSP access or Hermes integration.

From the MI50 checkout **after pulling the PR branch**, when production and the shared GPU are idle:

```bash
cd ~/ollama-gfx906
sudo docker exec ollama-mi50 ollama ps  # read-only idle check; do not stop it
sudo python3 -m unittest discover -s tests -p 'test_mtp_quality.py' -v
# Initial quality report already recorded on MI50; do not overwrite it.
# For a fresh rerun use a distinct result filename:
sudo python3 tests/validate_mtp_quality.py --confirm-production-idle \
  --output results/qwen4-mtp-quality-repeat.json
```

Do not pass the idle flag unless the operator actually checked. The smoke test compares deterministic responses and records tool-call JSON; it is deliberately strict and may flag harmless formatting differences, which still require manual review. Inspect `results/qwen4-mtp-quality.json` for failure details. A passing synthetic test is *not* proof of real-world tool safety. Do not connect this experiment to live MSP tickets, customer systems or Hermes during validation.

## Extended synthetic agent-workflow validation (new, not yet run on MI50)

`tests/validate_mtp_workflows.py` extends the previous six smoke cases. It runs **five deterministic scenarios per depth (0 and 2), ten scenario results total**: eight-turn memory, two separate synthetic cases plus owner/priority corrections; dependent three-tool `lookup_ticket` → `lookup_asset` → `lookup_maintenance` chain; retry-once after a synthetic timeout then success; stop-with-`UNAVAILABLE` after two synthetic failures; and a long synthetic log with START/MIDDLE/END marker recall over multiple follow-ups. The local `tests/test_mtp_workflows.py` tests only the harness logic, not Qwen4 quality. Incorrect or extra tool calls are failures; no actual tools execute or customer data is used.

All requests use the existing preflight-verified experimental container/port, the same aliases, `num_ctx=262144` (a **requested setting**, not proof of that many processed tokens), temperature 0, seed 42, and live runner-depth/full-offload checks **after every chat**. The script records all returned messages, step durations, `prompt_eval_count`, input length and SHA-256 for manual review; stops after unexpected tool calls, refuses to overwrite results, and unloads only an experimental alias. The default log is 1,200 fabricated entries, **not a full 262,144-token stress test**. Longer prompts increase VRAM load; run during a confirmed idle GPU window only. A passing test establishes neither Hermes compatibility nor operation under simultaneous GPU workloads.

From the MI50 checkout **after pulling the PR branch**, with sufficient free space and production idle:

```bash
cd ~/ollama-gfx906
git status --short
sudo docker exec ollama-mi50 ollama ps  # read-only: confirm it is idle
sudo python3 -m unittest discover -s tests -p 'test_mtp_workflows.py' -v
sudo python3 tests/validate_mtp_workflows.py --confirm-production-idle \
  --long-context-lines 1200 --output results/qwen4-mtp-workflows.json
python3 -m json.tool results/qwen4-mtp-workflows.json
```

Do not pass `--confirm-production-idle` before confirming GPU availability; never rerun to the same output path. Each scenario's `passed` flag and `checks` must be reviewed alongside the raw `steps`; strict output checks may reject benign wording, and success is a synthetic property, not proof of safe actions. If the harness reports a failure or exception, preserve the JSON and inspect it rather than changing production. Also compare per-step latency and prompt token counts across arms; this script does not assert a hard latency SLA or test the full 262K window.

## Release decision

**No-go for production / Hermes deployment or PR merge pending further evidence.** Required before considering rollout: (1) preserve complete raw benchmark JSON and runtime digests, (2) determine the historical base-model MTP settings, (3) independently repeat and inspect the operator-reported 12/12 initial quality result and run extended depth-0-vs-depth-2 synthetic workflows on the MI50, including failure/retry paths and long-context recall, (4) check longer prompts, tool-use accuracy, response length, latency, GPU memory and stability under controlled idle conditions, and (5) separately plan Hermes compatibility and rollback without changing the production container as part of this PR. Keep `ollama-mi50`, `ollama_models`, `127.0.0.1:11434`, and Hermes untouched.
