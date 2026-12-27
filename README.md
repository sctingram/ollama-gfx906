# ollama-gfx906

A reproducible Docker image for an **AMD Instinct MI50 32 GB (gfx906)**:
official Ollama **0.40.21** with a HIP backend built from source for gfx906
only, on ROCm **7.2.1** / rocBLAS ABI 5.

**Status: r1, not yet built or GPU-tested.** See [KNOWN-ISSUES.md](KNOWN-ISSUES.md).

## How the image is made

Ollama 0.40.21 runs inference through `llama-server` (llama.cpp `b12973`).
Each GPU backend lives in its own directory under `/usr/lib/ollama`. This
image follows upstream's own ROCm layout with three differences: the HIP
backend is built for gfx906, rocBLAS keeps its gfx906 Tensile files (upstream
deletes them), and the CUDA, Vulkan and MLX payloads are removed.

| Path in image | Source |
|---|---|
| `/usr/bin/ollama`, `/usr/lib/ollama/{llama-server,libggml-base*,libggml-cpu-*,libllama*,...}` | official `ollama/ollama:0.40.21`, unchanged |
| `/usr/lib/ollama/rocm_v7_2/libggml-hip.so` | built here: upstream preset `rocm_v7_2_user_arch`, `AMDGPU_TARGETS=gfx906`, locked Ollama and llama.cpp commits |
| `/usr/lib/ollama/rocm_v7_2/lib*.so*` | ROCm 7.2.1 runtime from the builder image (`librocblas.so.5`, `libhipblas`, `libamdhip64`, ...), bundled by upstream's install rules |
| `/usr/lib/ollama/rocm_v7_2/rocblas/library/` | ROCm 7.2.1 Tensile files, **gfx906 only** |

Every input is listed in [`versions.lock`](versions.lock): Ollama and
llama.cpp commits, the official, builder and runtime image digests, and
the CMake/Ninja checksums. The builder image is the same one upstream uses
for its ROCm stage (`rocm/dev-almalinux-8:7.2.1-complete`). The runtime base
matches the official image (`ubuntu:24.04`).

Image defaults: `OLLAMA_LLM_LIBRARY=rocm_v7_2`, flash attention on, `q4_0`
KV cache, 262144 context, 1 parallel request, models stored in `/models`.

## Build (Docker host with buildx and internet access)

The build doesn't touch the GPU or any existing container.

```bash
bash scripts/check.sh            # offline checks
bash scripts/resolve-locks.sh    # once: fills image digests and checksums
git diff versions.lock           # review, then commit
bash scripts/build.sh            # -> ollama-gfx906:0.40.21-r1
```

`resolve-locks.sh` stops if a tag no longer points at the locked commit.
`--check` verifies the lock without writing anything. `build.sh` refuses
unresolved locks and refuses tags that belong to the reference or stable
images. It writes the build log, `docker image inspect` output and a
SHA-256 list of every file in the Ollama payload to `results/`. Set
`BUILD_JOBS` to limit compile parallelism if RAM is tight.

The image runs `validate-image --static` during the build. That step fails
the build if:
- there is any GPU runner directory other than `rocm_v7_2`;
- `OLLAMA_LLM_LIBRARY` doesn't match that directory;
- rocBLAS exists outside it;
- there are no gfx906 Tensile files, or Tensile files remain for other
  architectures;
- any library has an unresolved dependency;
- `libggml-hip.so` doesn't pick up rocBLAS, hipBLAS and HIP from `rocm_v7_2`;
- `ollama --version` isn't 0.40.21.

## Run in isolation

The stable setup is never touched: container `ollama-mi50`, volume
`ollama_models`, `127.0.0.1:11434` and Hermes all stay as they are.

```bash
bash scripts/run-experimental.sh     # or: docker compose -f compose.yaml up -d (not both)
curl -fsS http://127.0.0.1:11435/api/version
```

| | Stable | Experimental |
|---|---|---|
| Container | `ollama-mi50` | `ollama-gfx906-test` (`--restart=no`) |
| Port | `127.0.0.1:11434` | `127.0.0.1:11435` |
| Models | `ollama_models` | `ollama_gfx906_models` (starts empty) |
| Image | `xxdoman/ollama-mi50:latest` | `ollama-gfx906:0.40.21-r1` (`--pull never`) |

The run script refuses to start if the container already exists, if port
11435 is taken or if the image isn't local. Both servers share the MI50's
VRAM, so only test while the stable model is idle.

## Validate (order matters)

```bash
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen3.5:9b
python3 tests/test_gpu.py --model qwen3.5:9b --require-full-offload

OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen4:35b-a3b
python3 tests/test_gpu.py --model qwen4:35b-a3b --require-full-offload
python3 tests/benchmark.py qwen4:35b-a3b
```

`test_gpu.py` checks five things: the version, a generation, `100% GPU`,
that the running `llama-server` mapped `libggml-hip.so` and
`librocblas.so.5` from `rocm_v7_2`, and that the log reports a gfx906
device. `benchmark.py` repeats the reference request (seed 42, temperature
0, 512 tokens, 262144 context) three times and compares runs 2–3 with the
reference 54.41 tok/s. Results go to `results/`. Equivalence also needs
matching output text, long-context allocation and Hermes tool-call behaviour
checked against port 11435. Don't point Hermes at it. Only try optimisations
once r1 is equivalent.

## Rollback and cleanup

Production is never switched, so rolling back just means removing the
experimental objects:

```bash
docker rm -f ollama-gfx906-test           # experimental container only
docker volume rm ollama_gfx906_models     # only if you also want to drop experimental models
```

Never remove or replace `ollama-mi50` or `ollama_models`.

## Reference baseline (user-supplied, not measured by this project)

| | |
|---|---|
| Image | `xxdoman/ollama-mi50:latest`, Ollama 0.40.21, ROCm 7.2.1, rocBLAS ABI 5 |
| gfx906 rocBLAS kernel files | 156 |
| Settings | 262144 context, q4_0 KV, flash attention, 1 parallel, 100% GPU |
| `qwen4:35b-a3b` generation | 53.83, 54.40, 54.41 tok/s; warmed mean **54.41** |

Exact samples are in `tests/baseline.json`.

## Upstream references

- Ollama v0.40.21: https://github.com/ollama/ollama/tree/v0.40.21. See
  `Dockerfile` (stage `llama-server-rocm_v7_2`) and `llama/server/CMakePresets.json`.
- llama.cpp b12973: https://github.com/ggml-org/llama.cpp/tree/b12973
- rocBLAS (ROCm 7.2.1): https://github.com/ROCm/rocm-libraries/tree/rocm-7.2.1/projects/rocblas
- Reference image (not used by this build): https://github.com/xxDoman/ollama-mi50-rocm7.2-optimized-gfx906
