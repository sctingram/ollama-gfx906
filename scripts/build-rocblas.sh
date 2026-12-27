#!/usr/bin/env bash
set -Eeuo pipefail
src="${1:?rocBLAS source directory required}"
cd "$src"
# rocBLAS 5.2 (ROCm 7.2) uses Tensile in this repo's shared/tensile tree.
# Use -a to request gfx906 explicitly; do not rely on default architecture set.
# -d installs build dependencies (including Tensile Python requirements).
# Builder is isolated; this does not install anything on the GPU host.
./install.sh -d -a gfx906
# Do not silently substitute the pre-installed ROCm rocBLAS.
find "$src" -name 'librocblas.so*' -type f -print | head -10
