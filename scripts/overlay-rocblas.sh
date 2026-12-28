#!/usr/bin/env bash
# Replace the stock ROCm 7.2.1 rocBLAS that upstream's install rules bundled
# into the runner directory with the gfx906 build from build-rocblas.sh.
# Runs inside the hip-builder stage only.
#
#   overlay-rocblas <rocblas prefix> <runner dir>
set -Eeuo pipefail
prefix="${1:?rocBLAS install prefix required}"
runner="${2:?runner directory required}"
manifest="$prefix/rocblas.sha256"
fail() { echo "ERROR: $*" >&2; exit 1; }

[[ -s "$manifest" ]] || fail "$manifest missing"
[[ -e "$runner/librocblas.so.5" ]] || fail "no bundled librocblas.so.5 in $runner to replace"
[[ -f "$runner/libggml-hip.so" ]] || fail "$runner/libggml-hip.so missing"

old_real="$(readlink -f "$runner/librocblas.so.5")"
new_real="$(readlink -f "$prefix/lib/librocblas.so.5")"
[[ "$(readelf -d "$new_real" | sed -n 's/.*SONAME.*\[\(.*\)\]/\1/p')" == librocblas.so.5 ]] \
  || fail "built rocBLAS SONAME is not librocblas.so.5"

# Every library the new rocBLAS needs must already be bundled next to it, or
# be a base system library the runtime image provides.
system_libs='^(libc|libm|libdl|librt|libpthread|libstdc\+\+|libgcc_s|ld-linux-x86-64)\.so'
while read -r need; do
  [[ "$need" =~ $system_libs ]] && continue
  [[ -e "$runner/$need" ]] || fail "new librocblas needs $need, which is not bundled in $runner"
done < <(readelf -d "$new_real" | sed -n 's/.*NEEDED.*\[\(.*\)\]/\1/p')
echo "Needed by stock rocBLAS: $(readelf -d "$old_real" | sed -n 's/.*NEEDED.*\[\(.*\)\]/\1/p' | tr '\n' ' ')"
echo "Needed by gfx906 rocBLAS: $(readelf -d "$new_real" | sed -n 's/.*NEEDED.*\[\(.*\)\]/\1/p' | tr '\n' ' ')"

rm -f "$runner"/librocblas.so*
cp -P "$prefix"/lib/librocblas.so.5* "$runner"/
rm -rf "$runner/rocblas/library"
mkdir -p "$runner/rocblas"
cp -a "$prefix/lib/rocblas/library" "$runner/rocblas/library"

# The runner must now hold exactly the files the rocBLAS build produced.
(cd "$runner" && sha256sum --quiet -c "$manifest") || fail 'overlay does not match the rocBLAS build manifest'
listed="$(grep -c 'rocblas/library/' "$manifest")"
present="$(find "$runner/rocblas/library" -type f | wc -l)"
(( listed == present )) || fail "rocblas/library has $present files, manifest lists $listed"
[[ "$(readlink -f "$runner/librocblas.so.5")" == "$runner"/* ]] || fail 'librocblas.so.5 resolves outside the runner'
echo "rocBLAS overlay OK: $(basename "$new_real") + $listed Tensile files (replaced $(basename "$old_real"))"
