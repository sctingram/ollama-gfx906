# Qwen4 MTP speculative decoding on MI50 (experimental only)

Status: **investigation and test harness prepared; no hardware MTP A/B run has been executed as part of this change**. Do not report a speedup until results from the MI50 are collected. Source review uses pinned Ollama v0.40.26 (`e26e8ad...`), not an untested upstream build.

## What the source establishes

Ollama v0.40.26's `llm/llama_server.go` supports draft type `draft-mtp` and launches the llama.cpp server with `--spec-type draft-mtp --spec-draft-n-max N --spec-draft-backend-sampling` when MTP metadata is detected and `N > 0`. In `api/types.go`, the `draft_num_predict` model/request option exists (default 4). Therefore, **try model-specific depth changes before rebuilding Ollama**. Actual MTP enablement still depends on the local Qwen4 model artifact carrying a supported MTP head or draft; a model name alone is not proof. The experiment refuses a run unless the *live* llama-server command line confirms MTP settings (or absence for the off arm).

Outside results do not establish a gain on this host. For example, Ollama issue #20187 reports on a **different 16 GB NVIDIA card with spilled model weights** that MTP depth 2 outperformed both depth 0 and 4, while depth 4 was slower on chat. Another MI50 tuning log records cases where speculative decoding *lost* speed. These are hypotheses for choosing test depths, not portable MI50 or Qwen4 results.

## Isolation boundaries

Production: `ollama-mi50`, `ollama_models`, `127.0.0.1:11434`, Hermes. **Do not stop, recreate, reconfigure, benchmark against or attach Hermes to any of these.** Experiments must use `ollama-gfx906-test`, `ollama_gfx906_models`, `127.0.0.1:11435`, plus the existing image and code. Both services compete for the same MI50 VRAM; run only during a user-confirmed idle window. Do not automatically start/stop production or create competing GPU workloads.

This tool never invokes `docker run`, `docker rm`, `docker stop`, pulls a model, edits Docker settings, or uses port 11434. It checks the test container name, loopback binding, separate model volume, and locked Ollama version. The explicit `--prepare` option creates three new aliases **only in the existing experimental model store**, refusing to overwrite them. Stop here if the test container is absent or altered; use `REPRODUCE.md` to inspect the setup rather than replacing anything automatically.

## Hardware experiment

From an up-to-date checkout containing `tests/benchmark_mtp.py`:

```bash
cd ~/ollama-gfx906
# READ-ONLY: confirm state, correct port, idle production, model, digest.
sudo docker ps --format 'table {{.Names}}\t{{.Ports}}'
curl -fsS http://127.0.0.1:11435/api/version
sudo docker exec ollama-gfx906-test ollama list
# Record base model metadata; do not pull a different model during the comparison.
mkdir -p results
curl -fsS http://127.0.0.1:11435/api/show -d '{"model":"qwen4:35b-a3b"}' > results/qwen4-mtp-base-show.json
# Explicit experimental-only model creation; inspect source before running.
sudo python3 tests/benchmark_mtp.py --prepare
# 512-token controlled A/B: same CPU-explanation prompt as historical baseline.
sudo python3 tests/benchmark_mtp.py --predict 512 --runs 3 --context 262144 --output results/qwen4-mtp-512.json
# Optional same-prompt 2048-token A/B (not equivalent to the historical prompt).
sudo python3 tests/benchmark_mtp.py --predict 2048 --runs 3 --context 262144 --output results/qwen4-mtp-2048.json
```

Because `--prepare` creates local aliases, check free disk space in the experimental volume before doing so. The benchmark never overwrites existing result paths. Each run validates full token count (`done_reason=length`, `eval_count=num_predict`), live MTP depth, and `100% GPU` status. A failed validation **aborts**, rather than counting a misleading result.

Experimental aliases: `qwen4-mtp-0:experiment` (speculation off), `qwen4-mtp-2:experiment`, `qwen4-mtp-4:experiment`. Exact GPU MTP availability is assessed at runtime. A `--prepare` failure can leave partial aliases; inspect `ollama list` and resolve only experimental aliases manually before another attempt. Do not use `ollama rm` without setting the experimental endpoint and inspecting the exact target model.

The harness runs six blocks in `0, 2, 4, 4, 2, 0` order, three requests per block by default; within-block first requests are cold and the last two are warmed. It unloads the preceding *experiment alias* before the next block. The code records base/alias digests, source version, current container image, complete prompt and hash, settings, token counts, timings, and block order. Interpretation must account for equal prompts reused within each block (prefix caching), and for the GPU being shared even though its production server is not changed.

## Interpretation and release gate

Historical baselines from the user's MI50/Ollama v0.40.26 results are **59.3038 tok/s** for 512 output tokens and **55.9074 tok/s** for 2048 output tokens. They used distinct prompts and were taken earlier. The 512 arm deliberately reuses the *historical 512 CPU-explanation prompt*; it must still generate all 512 tokens to qualify. The 2048 arm uses the corrected long prompt. Treat the historical numbers as **reference values only**, not the MTP off arm of a controlled test. Compare depth 2 and depth 4 to depth 0 measured in the *same experiment* with the *same prompt, exact model digest, context, offload, batch conditions, and idle GPU*. If the 512 prompt ends early, the harness aborts: record that result and change the whole experiment's prompt only with disclosure that the historic 59.30 reference is no longer like-for-like.

If the Qwen4 artifact lacks an MTP head or only supports a different draft mechanism, `runner_spec_verified` will fail for the MTP arm. That is a useful no-go finding: do not silently switch models or use speculation on an unsupported model. If model alias creation yields incompatible metadata, stop and inspect `ollama show --modelfile` on the test server. If available, retain per-run llama-server acceptance statistics; they are not exposed reliably by every Ollama response and are not fabricated by this harness.

A result is ready for further consideration only if all runs complete at requested length, depth on/off is confirmed in the actual runner, full GPU offload is shown, source/model digests match, observed latency and error rates are acceptable, and an independent repeated session reproduces the direction of the gain. No production rollout, Hermes routing change, or merge into main is implied.

Source pointers: upstream pinned `ollama/ollama` `llm/llama_server.go` (`appendDraftArgs`, `hasMTPDraft`), `api/types.go` (`DraftNumPredict`, default 4); project `scripts/run-experimental.sh` and `versions.lock`; issue https://github.com/ollama/ollama/issues/20187 ; MI50 external notes https://github.com/DByte308/MI50 ; Ollama model registry https://ollama.com/library/qwen4:35b-a3b .
