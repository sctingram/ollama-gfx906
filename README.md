# ollama-gfx906

Experimental source-built Ollama on **AMD Instinct MI50 32GB (gfx906)** with ROCm **7.2.1**, gfx906 HIP and rocBLAS/Tensile, upgraded from **0.40.21 to 0.40.26**. For the exact procedure, code walkthrough, validation, measurements, and rollback, see **[REPRODUCE.md](REPRODUCE.md)**.

## Status (reported on the user's MI50 host, December 2026)

The user successfully built and ran `ollama-gfx906:0.40.26-r1` in the isolated experimental container and observed Qwen4:35b-a3b with `100% GPU` offload. The 0.40.26 image is **built and GPU-tested on the user's host**, not just staged. The corrected 2,048-token benchmark completed all 2,048 tokens in three runs, averaging **55.9074 tokens/sec** across the two warmed runs. The 512-token benchmark averaged **59.3038 tokens/sec** warmed. These are different prompts/workloads, and the older 0.40.21 measurements are historical, not controlled A/B comparisons. Detailed evidence and caveats: [REPRODUCE.md](REPRODUCE.md).

## Quick path (read the runbook first)

```bash
cd ~/ollama-gfx906
git checkout dev/r1-reproducible-build
git pull --ff-only origin dev/r1-reproducible-build
bash scripts/check.sh
bash scripts/resolve-locks.sh --check
sudo env BUILDX_BUILDER=mi50nvme BUILD_JOBS=4 bash scripts/build.sh
# If ollama-gfx906-test exists, inspect and retire ONLY that test container first.
sudo bash scripts/run-experimental.sh
sudo docker exec ollama-gfx906-test ollama pull qwen4:35b-a3b
sudo python3 tests/test_gpu.py --model qwen4:35b-a3b --require-full-offload
sudo python3 tests/benchmark.py --model qwen4:35b-a3b --runs 3 --predict 512 --context 262144 --cache q4_0 --output results/qwen4-04026-512.json
sudo python3 tests/benchmark.py --model qwen4:35b-a3b --runs 3 --predict 2048 --context 262144 --cache q4_0 --output results/qwen4-04026-2048-fixed.json
```

`mi50nvme` is the user's existing Docker buildx builder, not created by this project. The benchmark needs Docker permissions, hence `sudo` on the original host. Do not modify production `ollama-mi50`, `ollama_models`, port 11434, or Hermes. Experiments use only `ollama-gfx906-test`, `ollama_gfx906_models`, host `127.0.0.1:11435`, and should run only when production is idle; both services share GPU VRAM. `scripts/run-experimental.sh` never overwrites an existing container. The alternative `compose.yaml` still references the older 0.40.21 image; use the script for this workflow.

`versions.lock` pins Ollama `e26e8ad74e547a85e3c723c7410cee2ffe87cedf`, llama.cpp `b13665` (`868803eb50d0c014f8c68a6ab94a877e90920416`), ROCm 7.2.1, rocBLAS 5.2.0, dependency revisions and image digests. Generated build logs, manifests and benchmark JSON live in gitignored `results/`; preserve separately. Remaining risks: [KNOWN-ISSUES.md](KNOWN-ISSUES.md).
