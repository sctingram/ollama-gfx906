# ollama-gfx906 — MI50 source-build experiment, r1

**Status: source build scaffold; not yet built or GPU-validated.** This project
is not a functional replacement for the existing server until the build and
GPU acceptance tests finish successfully. It deliberately does not copy
xxDoman's opaque HIP backend or rocBLAS kernel binaries.

## Objective and architecture

- GPU: AMD Instinct MI50 32 GB, gfx906.
- Application/CPU binaries: immutable official `ollama/ollama:0.40.21` image.
- HIP backend: build `libggml-hip.so` from *exactly* the Ollama v0.40.21
  source commit using ROCm 7.2.1's compiler and gfx906 target.
- rocBLAS 5.2 (ABI 5) and gfx906 Tensile library: build from a locked
  `ROCm/rocm-libraries` ROCm 7.2 source commit. No 6.3 prebuilt binaries.
- ROCm build/runtime: `rocm/dev-ubuntu-24.04:7.2.1-complete` locked to digest.
- Base image and commits must be pinned in a locally generated, reviewed
  `versions.lock`. The `build.sh` refuses floating tags/branches.
- GPU target can require unsupported patches: intentionally fail rather than
  quietly use another architecture, the stock rocBLAS library or the official
  backend. A source-built library's ABI must be checked before inference.

See [KNOWN-ISSUES.md](KNOWN-ISSUES.md) for gates that remain unverified.

## Build on a Linux machine with Docker Buildx and internet

At least ~150 GB free disk and ample RAM recommended for the ROCm/Tensile
build; compiling may take considerable time. The **build does not need to use
or stop the MI50**. Commands run from the project root:

```bash
./scripts/check.sh
./scripts/resolve-locks.sh    # once: record full Git SHAs and image digests
cat versions.lock              # review; commit alongside project in your own git repo
./scripts/build.sh             # image: ollama-gfx906:0.40.21-r1
```

`resolve-locks.sh` refuses to overwrite an existing lock. To update, archive
and deliberately replace it; never automatically float to a new release.
Do not commit the lock from an untrusted source without reviewing it. The
Dockerfile uses `docker buildx build --load` for linux/amd64.

If a compile fails, preserve the full Docker build log. Failures of Tensile
when targeting removed `gfx906` logic are **not repaired by a HIP override**.
The next necessary change would be an independently reviewed patch to the
locked ROCm 7.2 sources or to restore an appropriate gfx906 logic set. The
existence of 156 gfx906 files in your *stable* image is evidence of its working
configuration, not evidence that vanilla ROCm 7.2 can regenerate them. The
older SOLVE_TRI workaround must not be applied blindly (see `patches/`).

### Static image verification

`Dockerfile` invokes `validate-image --static` after copying artifacts. You can
also inspect the result:

```bash
docker run --rm --entrypoint /usr/local/bin/validate-image \
  ollama-gfx906:0.40.21-r1 --static
```

This checks basic linkage and gfx906 files, **not** GPU execution or model
compatibility. On any failure, do not start experiments against the GPU.

## Isolated GPU run (no Hermes changes)

Before starting a second workload, wait for the production model to be idle.
Even separate containers share 32 GB of VRAM, and another server can cause
partial CPU offload or OOM. Do not modify or stop `ollama-mi50`.

```bash
./scripts/run-experimental.sh
# OR (not both): docker compose -p ollama-gfx906-experiment up -d
curl -fsS http://127.0.0.1:11435/api/version
# Existing production server remains 127.0.0.1:11434.
```

Isolation properties: container `ollama-gfx906-test`, `restart=no`, local-only
host binding `127.0.0.1:11435`, fresh dedicated volume
`ollama_gfx906_models:/models`, GPU devices `/dev/kfd` and `/dev/dri`,
GID 991 for your supplied host configuration. Never mount `ollama_models`
into this test. No production Docker container, port mapping, model volume,
or Hermes configuration is changed. If the host's GPU access group is not
991, adjust only the experimental run script/Compose file after checking
`ls -ln /dev/kfd /dev/dri/render*`.

The experimental volume starts **empty**. Pulling a model uses extra disk
space and may consume network bandwidth:

```bash
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen3.5:9b
python3 tests/test_gpu.py --model qwen3.5:9b --require-full-offload
docker logs --tail 150 ollama-gfx906-test
docker exec ollama-gfx906-test ollama ps
```

After the smoke test, test Qwen4 in the experimental instance *only* (large
separate model download):

```bash
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen4:35b-a3b
python3 tests/test_gpu.py --model qwen4:35b-a3b --require-full-offload
python3 tests/benchmark.py qwen4:35b-a3b
```

The benchmark duplicates the supplied 512-token, seed 42, zero-temperature,
262144-context prompt three times and reports warmed runs 2–3 separately.
Confirm `ollama ps` shows 100% GPU before treating timings as comparable.
For meaningful equivalence, also check flash attention, q4_0 cache, exact
quantization/model digest, 262144 context, GPU memory, no spillover, and
Hermes API/tool-call behavior against the experimental endpoint without
pointing the live Hermes process to it. Long-context allocation, recurrent
models, and tool calling need their own tests; `test_gpu.py` is only a smoke
test. No benchmark or full-offload test has been run on this package yet.

## Rollback and cleanup

Rollback is trivial because production was never switched. To remove the
experimental container without removing the experimental models:

```bash
docker rm -f ollama-gfx906-test    # experimental container only
```

If and only if you also want to destroy **experimental** downloaded models:

```bash
docker volume rm ollama_gfx906_models
```

Do not issue `docker rm`, `docker volume rm`, or replace any production
object named `ollama-mi50` / `ollama_models`. No automatic promotion to
production is implemented; Hermes continues to use the existing endpoint.

## User-reported baseline (reference, not newly measured)

| Measurement | Reference |
|---|---|
| Ollama | 0.40.21 |
| ROCm | 7.2.1, rocBLAS 5.2 ABI |
| HIP backend | ~82 MB in `/usr/lib/ollama/rocm` |
| gfx906 kernel files | 156 (680 MB for all architecture kernel files) |
| Configuration | 262144 context; q4_0 KV; flash attention; 1 parallel request |
| GPU | AMD MI50 32 GB, reported 100% offload |
| Generation tok/s | 53.828, 54.405, 54.414; warmed mean **54.4095** |
| Model | `qwen4:35b-a3b`, 512-token response, seed 42, temperature 0 |

See `tests/baseline.json` for exact user-provided samples. Any improvement is
unproven until repeatable, controlled GPU benchmarks establish it.

## Upstream references and licensing

- Ollama: https://github.com/ollama/ollama (v0.40.21).
- ROCm/rocm-libraries: https://github.com/ROCm/rocm-libraries
- ROCm 7.2.1 rocBLAS source build:
  https://rocm.docs.amd.com/projects/rocBLAS/en/docs-7.2.1/install/Linux_Install_Guide.html
- Tensile gfx906 architecture support in older versions:
  https://rocm.docs.amd.com/projects/Tensile/en/docs-6.3.3/src/cli-reference/tensile-create-library-cli.html
- The working reference only (not included in this build):
  https://github.com/xxDoman/ollama-mi50-rocm7.2-optimized-gfx906
- Previous independent MI50 build notes (different versions):
  https://github.com/MTLoser/ollama-mi50-rocm71-build

Third-party code and container layers remain under their respective upstream
licenses. Review source redistribution and ROCm package licensing before
publishing an image. This project does not vend their sources or binaries.
