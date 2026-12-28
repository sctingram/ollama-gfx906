# ollama-gfx906

Experimental Docker image for AMD Instinct MI50 32GB (gfx906), upgrading Ollama **0.40.21 → 0.40.26** with ROCm **7.2.1**, source-built gfx906 HIP backend and rocBLAS 5.2.0/Tensile. Source revision: Ollama `e26e8ad74e547a85e3c723c7410cee2ffe87cedf`, llama.cpp `b13665` (`868803eb50d0c014f8c68a6ab94a877e90920416`). The `rocm_v7_2_user_arch` upstream preset remains available at v0.40.26. Keep the pre-existing `ollama-mi50` container, `ollama_models` volume, 11434 port and Hermes untouched.

**Status:** The **0.40.26 upgrade is staged but not Docker-built or MI50-tested**. Previous 0.40.21 custom build was tested by the user: 100% GPU offload, 262144 context, q4_0 KV, flash attention; Qwen4:35b-a3b warmed 512-token throughput 55.93 tok/s; separate 2048-token run 50.37 tok/s with readable output. Historical xxDoman warmed 54.41 tok/s is not a controlled same-session comparison (thinking mode not matched). No performance gains from 0.40.26 are verified.

## Build reproducibly

`versions.lock` pins the official Ollama and llama.cpp source commits, ROCm 7.2.1 / rocBLAS 5.2.0 / Tensile source, pinned tools and base image digests. The official 0.40.26 Docker image digest is intentionally **unresolved** and must be obtained on the Docker host. Do not reuse the old 0.40.21 image digest. `scripts/build.sh` refuses unresolved image references. Some `dnf`/`apt` dependencies remain unpinned; record built manifests.

```bash
cd ~/ollama-gfx906
git fetch origin
git checkout dev/r1-reproducible-build
git pull --ff-only origin dev/r1-reproducible-build
bash scripts/check.sh
bash scripts/resolve-locks.sh
git diff versions.lock  # verify new official image digest; commit the verified lock
bash scripts/build.sh  # experimental image ollama-gfx906:0.40.26-r1, never touches containers
```

The build preserves `/usr/lib/ollama/rocm_v7_2` with `OLLAMA_LLM_LIBRARY=rocm_v7_2`, builds gfx906 HIP from the locked llama.cpp, and overlays source-built gfx906 rocBLAS/Tensile; all other ROCm runtime libraries remain 7.2.1. Image defaults remain flash attention on, KV q4_0, context 262144, one parallel request. `scripts/validate-image.sh --static` checks libraries and the rocBLAS SHA256 manifest during the image build.

## Start and validate only on 11435

```bash
bash scripts/run-experimental.sh  # requires test container/11435 free; never removes anything
curl -fsS http://127.0.0.1:11435/api/version
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen4:35b-a3b
python3 tests/test_gpu.py --model qwen4:35b-a3b --require-full-offload
python3 tests/benchmark.py --model qwen4:35b-a3b --runs 3 --predict 512 --cache q4_0 --output results/mi50-026-q4.json
```

Experimental objects are `ollama-gfx906-test`, `ollama_gfx906_models`, host `127.0.0.1:11435` (`--restart=no`, `--pull never`). Production still uses `ollama-mi50`, `ollama_models`, 11434 and Hermes. **Both services share MI50 VRAM; run experiments only while production is idle.** `test_gpu.py` checks server version, valid generation with `think:false`, 100% GPU offload, mapped HIP/rocBLAS libraries and gfx906 logs. It correctly accepts thinking-only responses without treating absent final text as valid output. `benchmark.py` requires exact 512-token length stop, GPU offload after every run, matched config, and saves latency and throughput for all runs; historical 54.41 is labeled non-comparable.

## Performance experiments (not verified)

Only vary one factor at a time. Compare 0.40.21 and 0.40.26 on the same MI50 with the same model digest, prompt, explicit `think:false`, seed, 512 generated tokens, 262144 context, flash attention, and an otherwise idle GPU. Alternative `q8_0` and `f16` cache configurations may improve or reduce throughput; f16 at 262144 context may exhaust VRAM. To run a second variant, after saving results, **retire only the experimental test container** (never the volume or production), then start it with `EXPERIMENT_KV_CACHE_TYPE=q8_0 bash scripts/run-experimental.sh` and run `python3 tests/benchmark.py --cache q8_0 --output results/mi50-026-q8.json`. Repeat f16 only if memory permits. Test 2048-token completion, large context, ROCm errors and Hermes tool calling separately. Unmerged upstream quantized-KV flash attention ideas for gfx906 are not enabled here: https://github.com/ggml-org/llama.cpp/issues/31769.

## Rollback and evidence

Do not move Hermes or replace production. To retire only the experiment: `docker stop ollama-gfx906-test && docker rm ollama-gfx906-test`; optionally delete `ollama_gfx906_models` ONLY if experimental models may be lost. Build logs, runtime manifests and benchmark JSON live in `results/` (gitignored). Merge is blocked pending actual 0.40.26 GPU build, source digest verification, compatibility and performance results. See [KNOWN-ISSUES.md](KNOWN-ISSUES.md) and the draft PR.

Upstream references: https://github.com/ollama/ollama/tree/v0.40.26 · https://github.com/ggml-org/llama.cpp/tree/b13665 · https://github.com/ROCm/rocm-libraries/tree/rocm-7.2.1 · https://github.com/ROCm/rocm-libraries/issues/7026.
