#!/usr/bin/env bash
set -Eeuo pipefail
src="${1:?Ollama source required}"; out="${2:?output directory required}"
cd "$src"
# FetchContent pins and Ollama's own source dependencies are managed by its CMake tree.
# CMake target names can change between versions; fail rather than grab another backend.
cmake -S . -B /work/hip-build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_HIP_COMPILER=/opt/rocm/llvm/bin/clang++ \
  -DCMAKE_HIP_ARCHITECTURES=gfx906 \
  -DAMDGPU_TARGETS=gfx906 \
  -DGGML_HIP=ON -DGGML_CUDA=OFF \
  -DGGML_VULKAN=OFF -DGGML_NATIVE=OFF
cmake --build /work/hip-build --target ollama-local --parallel "${BUILD_JOBS:-4}"
mapfile -d '' candidates < <(find /work/hip-build -type f -name libggml-hip.so -print0)
if (( ${#candidates[@]} != 1 )); then
  printf 'ERROR: Expected exactly one source-built libggml-hip.so, found %d. Check Ollama CMake target/layout.\n' "${#candidates[@]}" >&2
  exit 1
fi
mkdir -p "$out"
install -m 0755 "${candidates[0]}" "$out/libggml-hip.so"
readelf -d "$out/libggml-hip.so" | grep -E 'SONAME|NEEDED' || true
# No prebuilt backend is ever imported from the official image.
