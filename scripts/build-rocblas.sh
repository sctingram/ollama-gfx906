#!/usr/bin/env bash
# Build rocBLAS (librocblas.so.5) and its Tensile kernel library for gfx906
# from the locked rocm-libraries checkout, the way rocBLAS's own rmake.py
# configures a Linux release build. Runs inside the rocblas-builder stage only.
#
#   build-rocblas <rocm-libraries checkout> <install prefix>
#
# Output: <prefix>/lib/librocblas.so.5*, <prefix>/lib/rocblas/library/*, and
# <prefix>/rocblas.sha256 (paths relative to <prefix>/lib) for later checks.
set -Eeuo pipefail
src="${1:?rocm-libraries checkout required}"
prefix="${2:?install prefix required}"
targets="${ROCBLAS_GPU_TARGETS:?ROCBLAS_GPU_TARGETS required}"
version="${ROCBLAS_VERSION:?ROCBLAS_VERSION required}"
python="${TENSILE_PYTHON:?TENSILE_PYTHON required}"
jobs="${BUILD_JOBS:-$(nproc)}"
rocblas_src="$src/projects/rocblas"
build=/work/rocblas-build
fail() { echo "ERROR: $*" >&2; exit 1; }

grep -q "set *( *VERSION_STRING \"${version//./\\.}\" *)" "$rocblas_src/CMakeLists.txt" \
  || fail "rocBLAS source is not version $version"
[[ -d "$src/shared/tensile/Tensile" ]] || fail "shared/tensile missing from $src"
[[ -d "$rocblas_src/library/src/blas3/Tensile/Logic/asm_full/vega20" ]] \
  || fail 'no vega20 (gfx906) Tensile logic in asm_full'
[[ -n "${PIP_CONSTRAINT:-}" && -f "$PIP_CONSTRAINT" ]] || fail 'PIP_CONSTRAINT must name the pinned constraints file'

# Upstream's toolchain file defaults to ROCm's amdclang/amdclang++; use them
# explicitly (the stage ENV sets clang/clang++ for the Ollama build).
# Tensile_COMPILER follows CMAKE_CXX_COMPILER, as in a default rmake.py build.
export CC=/opt/rocm/bin/amdclang CXX=/opt/rocm/bin/amdclang++

# Options match rmake.py defaults for a Linux release build, except:
#   GPU_TARGETS            only gfx906:xnack-
#   BUILD_WITH_HIPBLASLT   OFF: hipBLASLt has no gfx906 kernels, so that path
#                          can only fail on an MI50 (ROCBLAS_USE_HIPBLASLT=1)
#   clients                not built
cmake -S "$rocblas_src" -B "$build" -G Ninja \
  -DCMAKE_TOOLCHAIN_FILE="$rocblas_src/toolchain-linux.cmake" \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="$prefix" \
  -DCMAKE_INSTALL_LIBDIR=lib \
  -DROCM_PATH=/opt/rocm \
  -DCMAKE_PREFIX_PATH=/opt/rocm \
  -DCPACK_SET_DESTDIR=OFF \
  -DROCM_DISABLE_LDCONFIG=ON \
  -Dpython="$python" \
  -DGPU_TARGETS="$targets" \
  -DBUILD_WITH_TENSILE=ON \
  -DBUILD_WITH_HIPBLASLT=OFF \
  -DROCBLAS_TENSILE_DIR="$src/shared/tensile" \
  -DTensile_LOGIC=asm_full \
  -DTensile_CODE_OBJECT_VERSION=default \
  -DTensile_LIBRARY_FORMAT=msgpack \
  -DTensile_SEPARATE_ARCHITECTURES=ON \
  -DTensile_LAZY_LIBRARY_LOADING=ON \
  -DTensile_CPU_THREADS="$jobs" \
  -DBUILD_CLIENTS_TESTS=OFF \
  -DBUILD_CLIENTS_BENCHMARKS=OFF \
  -DBUILD_CLIENTS_SAMPLES=OFF

cache="$build/CMakeCache.txt"
grep -q "^GPU_TARGETS:.*=${targets}\$" "$cache" || fail "GPU_TARGETS in CMake cache is not exactly $targets"
grep -q '^BUILD_WITH_HIPBLASLT:.*=OFF$' "$cache" || fail 'BUILD_WITH_HIPBLASLT is not OFF'

cmake --build "$build" --parallel "$jobs"
cmake --install "$build" --strip

lib="$prefix/lib"
kernels="$lib/rocblas/library"
real="$(readlink -f "$lib/librocblas.so.5" 2>/dev/null || true)"
[[ -f "$real" ]] || fail "$lib/librocblas.so.5 was not installed"
[[ -d "$kernels" ]] || fail "$kernels was not installed"

# rocBLAS looks up TensileLibrary_lazy_<arch>.dat at the first GEMM call and
# aborts if it is missing; that is the failure this build exists to prevent.
[[ -s "$kernels/TensileLibrary_lazy_gfx906.dat" ]] || fail 'TensileLibrary_lazy_gfx906.dat not generated'
n="$(find "$kernels" -type f -name '*gfx906*' | wc -l)"
other="$(find "$kernels" -type f -name '*gfx[0-9]*' ! -name '*gfx906*' | wc -l)"
(( other == 0 )) || fail "$other Tensile files for other architectures"
echo "Generated $n gfx906 Tensile files ($(du -sh "$kernels" | cut -f1))"

# Device code inside librocblas.so itself (trsm, gemv, ... kernels that are
# not Tensile) must be gfx906 too.
if command -v roc-obj-ls >/dev/null 2>&1; then
  archs="$(roc-obj-ls "$real" 2>/dev/null | grep -o 'gfx[0-9a-f]*' | sort -u | tr '\n' ' ' || true)"
  echo "librocblas code objects: ${archs:-<none listed; bundles may be compressed>}"
  if [[ -n "$archs" && "$archs" != "gfx906 " ]]; then
    fail "expected only gfx906 code objects in librocblas, found: $archs"
  fi
else
  echo 'WARNING: roc-obj-ls not found; librocblas code objects not checked' >&2
fi

readelf -d "$real" | grep -E 'NEEDED|SONAME|RUNPATH|RPATH'
(
  cd "$lib"
  find "$(basename "$real")" rocblas/library -type f -print0 | sort -z | xargs -0 sha256sum
) > "$prefix/rocblas.sha256"
echo "rocBLAS $version for $targets: $(basename "$real"), manifest $prefix/rocblas.sha256 ($(wc -l < "$prefix/rocblas.sha256") files)"
