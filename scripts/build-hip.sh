#!/usr/bin/env bash
# Build libggml-hip.so for gfx906 the way upstream builds its rocm_v7_2 runner,
# then stage it with its ROCm 7.2.1 runtime dependencies under
# <out>/lib/ollama/rocm_v7_2. Runs inside the hip-builder stage only.
set -Eeuo pipefail
ollama_src="${1:?Ollama source directory required}"
llama_src="${2:?llama.cpp source directory required}"
out="${3:?output prefix required}"
targets="${AMDGPU_TARGETS:?AMDGPU_TARGETS required}"
jobs="${BUILD_JOBS:-$(nproc)}"
patch_dir=/work/patches/llama.cpp
build_dir="$ollama_src/build/llama-server-rocm_v7_2"
runner_dir="$out/lib/ollama/rocm_v7_2"

# Reviewed gfx906 patches (none in r1) go on top of the locked llama.cpp before
# Ollama's own compat patch, which CMake applies during configure.
shopt -s nullglob
for p in "$patch_dir"/*.patch; do
  echo "Applying $(basename "$p")"
  git -C "$llama_src" apply --check "$p"
  git -C "$llama_src" apply "$p"
done
shopt -u nullglob

cd "$ollama_src"
# rocm_v7_2_user_arch is upstream's preset for a custom architecture list.
# FETCHCONTENT_SOURCE_DIR_LLAMA_CPP uses the locked checkout instead of a
# network fetch of the tag; upstream's CMake still applies its compat patch.
cmake -S llama/server --preset rocm_v7_2_user_arch \
  -DAMDGPU_TARGETS="$targets" \
  -DFETCHCONTENT_SOURCE_DIR_LLAMA_CPP="$llama_src"
grep -q "^AMDGPU_TARGETS:.*=${targets}\$" "$build_dir/CMakeCache.txt" || {
  echo "ERROR: AMDGPU_TARGETS in CMake cache is not exactly ${targets}" >&2; exit 1; }
cmake --build "$build_dir" --target ggml-hip --parallel "$jobs"
cmake --install "$build_dir" --component llama-server --strip --prefix "$out"

[[ -f "$runner_dir/libggml-hip.so" ]] || {
  echo "ERROR: $runner_dir/libggml-hip.so was not installed" >&2
  find "$out" -maxdepth 4 >&2 || true
  exit 1
}
[[ -e "$runner_dir/librocblas.so.5" ]] || {
  echo 'ERROR: rocBLAS ABI 5 (librocblas.so.5) was not bundled' >&2; exit 1; }

# Code objects inside the backend must be gfx906 only.
if command -v roc-obj-ls >/dev/null 2>&1; then
  archs="$(roc-obj-ls "$runner_dir/libggml-hip.so" 2>/dev/null | grep -o 'gfx[0-9a-f]*' | sort -u | tr '\n' ' ' || true)"
  echo "libggml-hip.so code objects: ${archs:-<none listed>}"
  if [[ -n "$archs" && "$archs" != "gfx906 " ]]; then
    echo "ERROR: expected only gfx906 code objects, found: $archs" >&2; exit 1
  fi
else
  echo 'WARNING: roc-obj-ls not found; code object architecture not checked' >&2
fi

# Keep the ROCm 7.2.1 Tensile files for gfx906 and arch-independent files;
# drop every other architecture (upstream does the opposite for gfx900/gfx906).
lib="$runner_dir/rocblas/library"
[[ -d "$lib" ]] || { echo "ERROR: $lib missing" >&2; exit 1; }
find "$lib" -type f -name '*gfx[0-9]*' ! -name '*gfx906*' -delete
n="$(find "$lib" -type f -name '*gfx906*' | wc -l)"
(( n > 0 )) || { echo 'ERROR: ROCm rocBLAS has no gfx906 Tensile files' >&2; exit 1; }
echo "Kept $n gfx906 Tensile files ($(du -sh "$lib" | cut -f1))"

ls -l "$runner_dir"
readelf -d "$runner_dir/libggml-hip.so" | grep -E 'NEEDED|RUNPATH|RPATH'
