# Patches

r1 applies no patches of its own. Ollama's upstream llama.cpp compat patch
(`llama/compat/001-llama-cpp-hooks.patch`) is still applied by Ollama's CMake,
exactly as in the official build.

To add a gfx906 fix later:

1. Reproduce the failure on the experimental server and record the model,
   the log lines and the llama.cpp source location.
2. Put a unified diff against llama.cpp at `LLAMA_CPP_COMMIT` in
   `patches/llama.cpp/NNN-short-name.patch`. `build-hip.sh` applies them in
   name order with `git apply --check` first, before Ollama's compat patch.
3. Add a test that failed before the patch and passes after it.

The SOLVE_TRI CPU fallback used by older v0.18.2 / ROCm 7.1 MI50 builds must
not be carried over without a failing test on this stack.
