#!/usr/bin/env bash
# Static checks run inside the image at build time (and on demand):
#   docker run --rm --entrypoint validate-image ollama-gfx906:0.40.21-r1
# Proves layout and dynamic linkage only; it cannot prove GPU execution.
set -Eeuo pipefail
[[ "${1:---static}" == --static ]] || { echo 'Only --static is supported' >&2; exit 2; }

root=/usr/lib/ollama
runner="$root/rocm_v7_2"
backend="$runner/libggml-hip.so"
kernels="$runner/rocblas/library"
lock=/usr/share/ollama-gfx906/versions.lock
rocblas_manifest=/usr/share/ollama-gfx906/rocblas.sha256
fail() { echo "FAIL: $*" >&2; exit 1; }

expected_version="$(sed -n 's/^OLLAMA_VERSION=//p' "$lock")"
[[ -n "$expected_version" ]] || fail "OLLAMA_VERSION missing from $lock"

[[ -x /usr/bin/ollama ]] || fail '/usr/bin/ollama missing'
[[ -x "$root/llama-server" ]] || fail "$root/llama-server missing"
[[ -s "$backend" ]] || fail "$backend missing"

# Exactly one GPU runner directory, and it must match OLLAMA_LLM_LIBRARY.
# (Ollama skips every runner directory whose name differs from that value.)
mapfile -t gpu_dirs < <(find "$root" -mindepth 2 -maxdepth 2 -name '*ggml-*' -printf '%h\n' | sort -u)
[[ "${gpu_dirs[*]}" == "$runner" ]] || fail "expected only $runner, found: ${gpu_dirs[*]:-none}"
[[ "${OLLAMA_LLM_LIBRARY:-}" == "$(basename "$runner")" ]] \
  || fail "OLLAMA_LLM_LIBRARY='${OLLAMA_LLM_LIBRARY:-}' does not match $(basename "$runner")"

# rocBLAS must exist exactly once, next to the backend.
mapfile -t rocblas < <(find / -xdev -name 'librocblas.so*' \( -type f -o -type l \) 2>/dev/null | sort)
for f in "${rocblas[@]}"; do
  [[ "$f" == "$runner"/* ]] || fail "unexpected rocBLAS outside $runner: $f"
done
[[ -e "$runner/librocblas.so.5" ]] || fail 'librocblas.so.5 (ABI 5) missing'

num="$(find "$kernels" -type f -name '*gfx906*' 2>/dev/null | wc -l)"
(( num > 0 )) || fail "no gfx906 Tensile files in $kernels"
other="$(find "$kernels" -type f -name '*gfx[0-9]*' ! -name '*gfx906*' | wc -l)"
(( other == 0 )) || fail "$other non-gfx906 Tensile files left in $kernels"
# rocBLAS throws at the first GEMM without this index (stock ROCm 7.2.1 has none).
[[ -s "$kernels/TensileLibrary_lazy_gfx906.dat" ]] || fail 'TensileLibrary_lazy_gfx906.dat missing'

# The runner's rocBLAS must be exactly the gfx906 source build, not stock files.
[[ -s "$rocblas_manifest" ]] || fail "$rocblas_manifest missing"
(cd "$runner" && sha256sum --quiet -c "$rocblas_manifest") \
  || fail 'runner rocBLAS does not match the gfx906 build manifest'
listed="$(grep -c ' rocblas/library/' "$rocblas_manifest")"
present="$(find "$kernels" -type f | wc -l)"
(( listed == present )) || fail "$kernels has $present files, manifest lists $listed"
rocblas_real="$(readlink -f "$runner/librocblas.so.5")"
grep -q " $(basename "$rocblas_real")\$" "$rocblas_manifest" \
  || fail "librocblas.so.5 -> $(basename "$rocblas_real"), which is not the gfx906 build"

# Linkage as the runner sees it: Ollama starts llama-server with
# LD_LIBRARY_PATH set to the lib root plus the selected runner directory.
runner_path="$root:$runner"
ldd_out="$(LD_LIBRARY_PATH="$runner_path" ldd "$backend")"
echo "$ldd_out"
if grep -q 'not found' <<<"$ldd_out"; then fail 'unresolved libggml-hip.so dependencies'; fi
for soname in librocblas.so.5 libamdhip64.so libhipblas.so; do
  grep -Eq "^[[:space:]]*${soname//./\\.}[^ ]* => ${runner}/" <<<"$ldd_out" \
    || fail "$soname not resolved from $runner"
done
# The backend's ldd above already covers its whole ROCm tree. Check the CPU
# payload the runner loads too (other official leftovers are never loaded).
while IFS= read -r -d '' elf; do
  out="$(LD_LIBRARY_PATH="$runner_path" ldd "$elf" 2>&1 || true)"
  if grep -q 'not found' <<<"$out"; then echo "$out" >&2; fail "unresolved dependencies in $elf"; fi
done < <(find "$root" -maxdepth 1 -type f \( -name llama-server -o -name 'libggml*.so*' \
           -o -name 'libllama*.so*' -o -name 'libmtmd*.so*' \) -print0)

version="$(/usr/bin/ollama --version 2>&1 || true)"
echo "$version"
grep -q "version is ${expected_version//./\\.}\$" <<<"$version" || fail "ollama version is not $expected_version"

if (( num != 156 )); then
  echo "NOTE: $num gfx906 Tensile files (the ollama-mi50 reference reports 156)"
fi
printf 'Static validation OK: %s gfx906 Tensile files, source-built rocBLAS %s in %s (not GPU-tested)\n' \
  "$num" "$(basename "$rocblas_real")" "$runner"
