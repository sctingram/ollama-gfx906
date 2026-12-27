#!/usr/bin/env bash
set -Eeuo pipefail
[[ "${1:---static}" == --static ]] || { echo 'Only --static is supported inside the image' >&2; exit 2; }
backend=/usr/lib/ollama/rocm/libggml-hip.so
rocblas=/opt/gfx906/lib/librocblas.so.5
kernels=/opt/gfx906/lib/rocblas/library
[[ -s /bin/ollama && -s "$backend" && -s "$rocblas" ]] || { echo 'Missing Ollama, HIP backend or rocBLAS binary' >&2; exit 1; }
[[ -d "$kernels" ]] || { echo 'Missing rocBLAS Tensile library' >&2; exit 1; }
num="$(find "$kernels" -maxdepth 1 -type f -iname '*gfx906*' | wc -l)"
(( num > 0 )) || { echo 'No gfx906 kernels in Tensile library' >&2; exit 1; }
ldd "$backend" | tee /tmp/gfx906-ldd.txt
if grep -q 'not found' /tmp/gfx906-ldd.txt; then echo 'Unresolved HIP dependencies' >&2; exit 1; fi
readelf -d "$backend" | grep -q 'librocblas.so.5' || { echo 'Backend is not linked to rocBLAS ABI 5' >&2; exit 1; }
grep -E 'librocblas.so.5 => /opt/gfx906/lib/librocblas.so.5' /tmp/gfx906-ldd.txt >/dev/null || {
  echo 'Loader did not select source-built rocBLAS; refusing stock ROCm fallback' >&2; exit 1;
}
/bin/ollama --version
printf 'Static validation OK: %s gfx906 kernel files (not GPU-tested)\n' "$num"
