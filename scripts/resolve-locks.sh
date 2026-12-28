#!/usr/bin/env bash
# Fill and verify versions.lock on a networked Docker host.
#   bash scripts/resolve-locks.sh          fill empty digests/checksums, verify the rest
#   bash scripts/resolve-locks.sh --check  verify only; never writes
# Source commits are never changed here: if a tag no longer points at the
# locked commit the script stops, and a human decides.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
mode="${1:-write}"
lock=versions.lock
for c in docker git curl sha256sum; do
  command -v "$c" >/dev/null || { echo "$c is required" >&2; exit 1; }
done
docker buildx version >/dev/null || { echo 'docker buildx is required' >&2; exit 1; }
# shellcheck source=/dev/null
source "$lock"
fail() { echo "ERROR: $*" >&2; exit 1; }

peeled_tag() {  # repo tag -> commit SHA (follows annotated tags)
  local out
  out="$(git ls-remote "$1" "refs/tags/$2" "refs/tags/$2^{}")"
  awk -v t="refs/tags/$2^{}" '$2==t {print $1; f=1} END {if (!f) exit 1}' <<<"$out" \
    || awk 'NR==1 {print $1}' <<<"$out"
}

got="$(peeled_tag https://github.com/ollama/ollama.git "$OLLAMA_TAG")"
[[ "$got" == "$OLLAMA_COMMIT" ]] || fail "ollama $OLLAMA_TAG is $got, lock has $OLLAMA_COMMIT"
got="$(curl -fsSL "https://raw.githubusercontent.com/ollama/ollama/$OLLAMA_COMMIT/LLAMA_CPP_VERSION" | tr -d '[:space:]')"
[[ "$got" == "$LLAMA_CPP_TAG" ]] || fail "LLAMA_CPP_VERSION at $OLLAMA_COMMIT is $got, lock has $LLAMA_CPP_TAG"
got="$(peeled_tag https://github.com/ggml-org/llama.cpp.git "$LLAMA_CPP_TAG")"
[[ "$got" == "$LLAMA_CPP_COMMIT" ]] || fail "llama.cpp $LLAMA_CPP_TAG is $got, lock has $LLAMA_CPP_COMMIT"
got="$(peeled_tag https://github.com/ROCm/rocm-libraries.git "$ROCM_LIBRARIES_TAG")"
[[ "$got" == "$ROCM_LIBRARIES_COMMIT" ]] \
  || fail "rocm-libraries $ROCM_LIBRARIES_TAG is $got, lock has $ROCM_LIBRARIES_COMMIT"
got="$(curl -fsSL "https://raw.githubusercontent.com/ROCm/rocm-libraries/$ROCM_LIBRARIES_COMMIT/projects/rocblas/CMakeLists.txt" \
  | sed -n 's/.*set *( *VERSION_STRING "\([0-9.]*\)" *).*/\1/p' | head -n1)"
[[ "$got" == "$ROCBLAS_VERSION" ]] || fail "rocBLAS at $ROCM_LIBRARIES_COMMIT is $got, lock has $ROCBLAS_VERSION"
got="$(peeled_tag https://github.com/msgpack/msgpack-c.git "$MSGPACK_CXX_TAG")"
[[ "$got" == "$MSGPACK_CXX_COMMIT" ]] || fail "msgpack-c $MSGPACK_CXX_TAG is $got, lock has $MSGPACK_CXX_COMMIT"
echo "Source commits verified: ollama $OLLAMA_TAG, llama.cpp $LLAMA_CPP_TAG," \
  "rocm-libraries $ROCM_LIBRARIES_TAG (rocBLAS $ROCBLAS_VERSION), msgpack-c $MSGPACK_CXX_TAG"

declare -A updates=()
image_digest() {
  docker buildx imagetools inspect "$1" | awk '/^Digest:/ {if (!found++) print $2}'
}
for v in OFFICIAL_IMAGE BUILDER_IMAGE RUNTIME_IMAGE; do
  ref="${!v}"; tag_ref="${ref%@*}"
  digest="$(image_digest "$tag_ref")"
  [[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]] || fail "cannot resolve $tag_ref"
  if [[ "$ref" == *@sha256:* ]]; then
    [[ "${ref#*@}" == "$digest" ]] \
      || echo "WARNING: $tag_ref now points to $digest; lock keeps ${ref#*@}" >&2
  else
    updates[$v]="$tag_ref@$digest"
  fi
done

file_sha() {
  local tmp; tmp="$(mktemp)"
  curl --retry 3 -fsSL -o "$tmp" "$1"; sha256sum "$tmp" | cut -d' ' -f1; rm -f "$tmp"
}
check_sha() {  # var url
  local now; now="$(file_sha "$2")"
  if [[ -z "${!1}" ]]; then updates[$1]="$now"
  elif [[ "${!1}" != "$now" ]]; then fail "$1 mismatch for $2: lock ${!1}, download $now"
  fi
}
check_sha CMAKE_SHA256 "https://github.com/Kitware/CMake/releases/download/v${CMAKE_VERSION}/cmake-${CMAKE_VERSION}-linux-x86_64.tar.gz"
check_sha NINJA_SHA256 "https://github.com/ninja-build/ninja/releases/download/v${NINJA_VERSION}/ninja-linux.zip"

if (( ${#updates[@]} == 0 )); then echo 'versions.lock is complete and verified.'; exit 0; fi
if [[ "$mode" == --check ]]; then
  printf 'Unresolved: %s\n' "${!updates[@]}" >&2; exit 1
fi
tmp="$(mktemp)"
cp "$lock" "$tmp"
for k in "${!updates[@]}"; do
  sed -i "s|^${k}=.*|${k}=${updates[$k]}|" "$tmp"
  echo "  $k=${updates[$k]}"
done
mv "$tmp" "$lock"
echo 'Updated versions.lock. Review with "git diff versions.lock" and commit it.'
