# Reproduce the MI50 gfx906 Ollama build and benchmark

This is the reproducibility runbook for the `dev/r1-reproducible-build` branch. It records what the user did on the Hermes/MI50 host, **how the checked-in scripts implement it**, what failed during benchmarking, how the benchmark was corrected, and exactly how to reproduce and verify the measurements. Host performance figures below were supplied by the user; they were not remeasured by GitHub CI.

## Scope and prerequisites

- Host: Linux x86-64 with AMD Instinct MI50 32 GB (gfx906), compatible ROCm kernel driver and `/dev/kfd` and `/dev/dri` devices. Install git, curl, Bash, Python 3, Docker with buildx, and allow adequate NVMe storage for compilation.
- The user's NVMe-backed Docker buildx builder was named `mi50nvme`, with `BUILD_JOBS=4` to limit compilation memory. Other hosts need to create/select their own builder.
- **Do not touch production** `ollama-mi50`, its volume `ollama_models`, port 11434 or Hermes. The experiment is `ollama-gfx906-test`, model volume `ollama_gfx906_models`, and **host-only** `127.0.0.1:11435` mapped to port 11434 inside the container. Both use the same physical GPU. Run GPU tests only when production is idle; checking `ollama ps` alone does not guarantee no new workload will start.
- Do not run `compose.yaml` for the 0.40.26 upgrade: that file still names `ollama-gfx906:0.40.21-r1`. Prefer `scripts/run-experimental.sh`.

## 1. Source and lock verification

```bash
git clone https://github.com/sctingram/ollama-gfx906.git
cd ollama-gfx906
git checkout dev/r1-reproducible-build
git pull --ff-only origin dev/r1-reproducible-build
git rev-parse HEAD     # record this commit with any results
cat versions.lock     # record the exact inputs
bash scripts/check.sh
bash scripts/resolve-locks.sh --check
```

`versions.lock` currently records Ollama `0.40.26` / commit `e26e8ad74e547a85e3c723c7410cee2ffe87cedf`, llama.cpp `b13665` / commit `868803eb50d0c014f8c68a6ab94a877e90920416`, ROCm `7.2.1` with rocm-libraries commit `dabb6df2b988f8eabed1e2fecefaaf4e818bc7ef`, rocBLAS `5.2.0` with `gfx906:xnack-`, msgpack-c `cpp-3.0.1`, base-image digests, and CMake/Ninja download checksums. If moving to a newer version with *missing* digests, run `bash scripts/resolve-locks.sh`, review `git diff versions.lock` and commit the verified lock. `resolve-locks.sh` checks tag-to-commit mapping and pinned tarball/image hashes; it does not silently rewrite source commits. `--check` is read-only but requires internet and Docker buildx.

`scripts/check.sh` checks Bash syntax, optionally runs shellcheck, compiles Python and runs offline tests without requiring a GPU. Some OS package and Python dependencies remain unpinned: locked sources and manifests improve repeatability but cannot guarantee bit-identical rebuilds.

## 2. How the build code works

1. `scripts/build.sh` reads `versions.lock`, refuses unpinned Docker base images or wrong GPU target, refuses using the production image tag, then runs the multi-stage `Dockerfile` using pinned build arguments. It creates an image only; it never replaces a container or models.
2. `scripts/build-hip.sh` uses Ollama's `rocm_v7_2_user_arch` CMake preset and the pinned llama.cpp checkout, sets `AMDGPU_TARGETS=gfx906`, builds and installs the gfx906 `libggml-hip.so` backend in `/usr/lib/ollama/rocm_v7_2`. `OLLAMA_LLM_LIBRARY=rocm_v7_2` selects that backend.
3. `scripts/build-rocblas.sh` builds rocBLAS 5.2.0/Tensile from the locked ROCm source for gfx906. `scripts/overlay-rocblas.sh` overlays the custom rocBLAS library/kernel payload into the ROCm 7.2.1 runner; stock ROCm 7.2.1 rocBLAS lacks required gfx906 Tensile kernels. The other ROCm runtime libraries remain 7.2.1.
4. `scripts/validate-image.sh` verifies the runner libraries and SHA-256 manifests during the build. `build.sh` saves a dated `results/build-*.log`, `results/image-inspect-*.json`, `results/payload-*.sha256`, and `results/rocblas-*.sha256` for later verification.
5. `scripts/run-experimental.sh` refuses to overwrite an existing experiment or bind an occupied port, passes GPU devices and needed groups, creates/uses only the experimental volume, and starts the image without a restart policy. It uses `OLLAMA_KV_CACHE_TYPE=q4_0` by default; flash attention, 262144 context and one parallel request are image defaults.

Build on a prepared host:

```bash
sudo docker buildx ls
sudo env BUILDX_BUILDER=mi50nvme BUILD_JOBS=4 bash scripts/build.sh
sudo docker images ollama-gfx906
sudo docker image inspect ollama-gfx906:0.40.26-r1 --format '{{.Id}}'
ls -lh results/build-*.log results/image-inspect-*.json results/payload-*.sha256 results/rocblas-*.sha256
```

If `mi50nvme` does not exist, substitute an actual builder. On the original host disk space was monitored with `df -h / /mnt/ollama`. The successful build emitted three Docker `InvalidDefaultArgInFrom` warnings, which were nonfatal. If a build fails, inspect the last part of the latest `results/build-*.log`, and do not proceed with an incomplete image.

## 3. Recreate only the experimental service

If an older experimental container exists, document its image, volume, and restart policy, ensure production is idle, and remove **only** the experiment:

```bash
sudo docker inspect ollama-gfx906-test --format 'Image={{.Config.Image}} Restart={{.HostConfig.RestartPolicy.Name}}'
sudo docker inspect ollama-gfx906-test --format '{{json .Mounts}}'
sudo docker exec ollama-mi50 ollama ps
sudo docker stop ollama-gfx906-test
sudo docker rm ollama-gfx906-test
```

Skip inspect/stop/remove if no experimental container exists. Never remove the `ollama_gfx906_models` volume. Then:

```bash
sudo bash scripts/run-experimental.sh
sudo docker inspect ollama-gfx906-test --format '{{.Config.Image}}'
curl -fsS http://127.0.0.1:11435/api/version
sudo docker logs ollama-gfx906-test 2>&1 | grep -E 'gfx906|inference compute|library=rocm' | tail -20
sudo docker exec ollama-gfx906-test ollama pull qwen4:35b-a3b
sudo docker exec ollama-gfx906-test ollama list
sudo python3 tests/test_gpu.py --model qwen4:35b-a3b --require-full-offload
sudo docker exec ollama-gfx906-test ollama ps
```

Expected image `ollama-gfx906:0.40.26-r1`, API version `0.40.26`, `gfx906`/ROCm in logs, and `100% GPU` on `ollama ps`. `tests/test_gpu.py` checks API version against the lock, model presence, a nonempty generation (explicit `think:false`), positive timing, loaded `libggml-hip.so` and `librocblas.so.5` paths, the gfx906 log, and full offload when requested. A prior Qwen3.5 short-response test returned thinking text only because it exhausted a 24-token limit before a final answer; explicitly disabling thinking produced `GPU TEST PASSED`. This is a smoke test, not a quality, tool-call, or long-context test.

## 4. Repeat both benchmarks

The user's `hermes` account lacked permission to use the Docker daemon, so `sudo python3` was necessary: the benchmark calls `docker inspect` and `docker exec` itself. Check that production is idle first:

```bash
sudo docker exec ollama-mi50 ollama ps
sudo docker inspect ollama-gfx906-test --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -E 'OLLAMA_(KV_CACHE_TYPE|FLASH_ATTENTION|NUM_PARALLEL)'
sudo python3 tests/benchmark.py --model qwen4:35b-a3b --runs 3 --predict 512 --context 262144 --cache q4_0 --output results/qwen4-04026-512.json
sudo python3 tests/benchmark.py --model qwen4:35b-a3b --runs 3 --predict 2048 --context 262144 --cache q4_0 --output results/qwen4-04026-2048-fixed.json
```

Record the exact model digest with `sudo docker exec ollama-gfx906-test ollama list` and `sudo docker exec ollama-gfx906-test ollama show qwen4:35b-a3b`; keep the Git HEAD and image ID with the JSON. `--cache q4_0` is a **label and validation**, not a setting applied to the server. The script verifies `OLLAMA_KV_CACHE_TYPE=q4_0`, `OLLAMA_FLASH_ATTENTION=1`, and `OLLAMA_NUM_PARALLEL=1`. To try another cache type, stop/remove **only** the experiment and recreate with `EXPERIMENT_KV_CACHE_TYPE=q8_0 bash scripts/run-experimental.sh`, then pass `--cache q8_0`. `f16` at 262144 configured context may exhaust MI50 VRAM.

### Exactly what benchmark.py does

- Uses only `http://127.0.0.1:11435` and first checks that `/api/version` matches `versions.lock`.
- Sends `/api/generate` with `stream:false`, `think:false`, `keep_alive:10m`, `num_ctx:262144`, `num_predict` from `--predict`, `temperature:0`, and `seed:42`.
- At 512 tokens or less, uses the baseline CPU-explanation prompt from `tests/baseline.json`. For predictions over 512 tokens, it uses a fixed prompt asking for 1,000 long numbered explanations of computer-architecture concepts. **These are different workloads.**
- Records actual `eval_count`, `eval_duration`, `prompt_eval_count`, `prompt_eval_duration`, `total_duration`, loading duration, `done_reason`, `full_length`, and `early_stop`. Generation tok/s is `eval_count * 1e9 / eval_duration` (Ollama timings are nanoseconds); total wall time is **not** its denominator.
- Accepts normal `done_reason` of `length` or `stop` if `done:true`, token count is positive and no greater than `num_predict`, duration is positive, and no error occurred. Verifies the named model appears as `100% GPU` via `docker exec ollama-gfx906-test ollama ps` **after every run**.
- Prints each run and writes JSON. `warmed_mean_tps` averages runs 2 onward, excluding the first (cold) run; the historical xxDoman baseline is tagged `comparable:false`. This warmed average **currently does not automatically exclude early stops**, so inspect each run before calling it sustained full-length throughput.

### Why the benchmark was wrong and what changed

1. The original long benchmark reused the short CPU-explanation prompt and required `done_reason:length` and `eval_count==2048`. Qwen4 naturally finished its answer after **577 tokens**, with normal `done_reason:stop`. `num_predict=2048` sets a *maximum*, not a guaranteed generation length.
2. The validation was corrected to accept `stop` or `length`, retain actual counts, check abnormal completions, and mark `early_stop` separately; a 577-token valid response is no longer mislabeled as a failed API call.
3. For `predict>512`, the script now uses the long numbered-entry prompt and records `full_length=(count==predict and done_reason=='length')` and `early_stop=(count<predict)`. The user then obtained 2,048 tokens on each of three runs. **No Ollama or Docker image change was needed to fix the measurement.**
4. A *genuine* 2048-token run must show `generated_tokens:2048`, `done_reason:length`, `full_length:true`, and `early_stop:false` for each record. If one ends early, tune the prompt and rerun; do not treat the warmed average as full-length sustained speed. The script does not yet record a prompt hash/version, so preserve the project commit and script beside the result JSON.

### User-reported Qwen4 measurements (Ollama 0.40.26, MI50, q4_0 KV, 262144 context)

| Workload | Cold run | Warm run 2 | Warm run 3 | Warm mean | Completion |
| --- | ---: | ---: | ---: | ---: | --- |
| 512-token short CPU prompt | 59.1218 | 59.3361 | 59.2714 | **59.3038 tok/s** | 512 tokens in each run; `length` |
| Old 2048-token maximum, short CPU prompt | 57.8062 | 57.8604 | 57.9240 | **57.8922 tok/s** | Only 577 tokens in each run; natural `stop`, **not** sustained 2048 |
| Corrected 2048-token maximum, long numbered prompt | 52.5280 | 55.9220 | 55.8928 | **55.9074 tok/s** | All 2048; `length`, `full_length:true`, `early_stop:false` |

Generation rates above are tokens/sec. The corrected cold run generated 2048 tokens in 38,988,728,000 ns of eval time and spent ~9.52 seconds loading the model. The earlier custom Ollama 0.40.21 512-token warmed result was **55.93 tok/s**, and the historical xxDoman 0.40.21 warmed reference was **54.41 tok/s**. They were collected in different sessions; the xxDoman thinking setting is unknown. They are **not** controlled same-session A/B results. The 512 vs 2048 results use different prompts, so their difference is not exclusively attributable to length.

## 5. Verify JSON and retain evidence

```bash
python3 - <<'PY'
import json
for name in ('results/qwen4-04026-512.json', 'results/qwen4-04026-2048-fixed.json'):
    data = json.load(open(name))
    warm = data['runs'][1:]
    print(name, 'server', data['ollama_version'], 'requested', data['predict'])
    for r in data['runs']:
        full = (r['generated_tokens'] == data['predict'] and r['done_reason'] == 'length')
        print(r['run'], r['generated_tokens'], r['done_reason'], full, round(r['generation_tps'], 4))
    if all(r['generated_tokens'] == data['predict'] and r['done_reason'] == 'length' for r in warm):
        print('sustained warm mean', sum(r['generation_tps'] for r in warm) / len(warm))
    else:
        print('NOT a full-length sustained warm measurement')
PY
```

Preserve Git HEAD, `versions.lock`, image/container inspect, `build-*.log`, `payload-*.sha256`, `rocblas-*.sha256`, model digest, environment, `ollama ps`, ROCm logs, all benchmark JSON, and confirmation that production was idle. `results/` is gitignored; archive it securely outside Git. Do not commit generated benchmark JSON, model files, unreviewed logs, credentials, or `tests/benchmark.py.bak` to GitHub.

For a controlled upgrade comparison, hold the same GPU, model digest, prompt, `think:false`, seed, temperature, context, KV type, flash attention, generation length, and idle conditions fixed for both versions; measure repeated **full-length** warm runs in the same test session. Also test output quality, Hermes tool/function calls, and actual long-context processing separately.

To roll back, stop/remove **only** `ollama-gfx906-test`, then launch a previously built experimental image using `IMAGE_TAG` with `scripts/run-experimental.sh`. Never delete the production container, models, or Hermes configuration. See [KNOWN-ISSUES.md](KNOWN-ISSUES.md) for remaining limits.
