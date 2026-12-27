#!/usr/bin/env bash
# Build the experimental image from versions.lock. Touches no container,
# volume, port or Hermes setting; only creates/updates the IMAGE_TAG image.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
lock=versions.lock
[[ -f "$lock" ]] || { echo "Missing $lock" >&2; exit 1; }
# shellcheck source=/dev/null
source "$lock"

fail() { echo "ERROR: $*" >&2; exit 1; }
for v in OFFICIAL_IMAGE BUILDER_IMAGE RUNTIME_IMAGE; do
  [[ "${!v:-}" =~ @sha256:[a-f0-9]{64}$ ]] \
    || fail "$v is not digest-locked ('${!v:-}'). Run: bash scripts/resolve-locks.sh"
done
for v in OLLAMA_COMMIT LLAMA_CPP_COMMIT ROCM_LIBRARIES_COMMIT MSGPACK_CXX_COMMIT; do
  [[ "${!v:-}" =~ ^[a-f0-9]{40}$ ]] || fail "$v must be a full git SHA"
done
[[ "${ROCBLAS_VERSION:-}" =~ ^5\.[0-9]+\.[0-9]+$ ]] || fail "ROCBLAS_VERSION must be ABI 5 (5.x.y)"
[[ "${ROCBLAS_GPU_TARGETS:-}" =~ ^gfx906(:xnack[+-])?$ ]] || fail "ROCBLAS_GPU_TARGETS must be gfx906 only"
[[ "${TENSILE_PYTHON_VERSION:-}" =~ ^3\.[0-9]+$ ]] || fail "TENSILE_PYTHON_VERSION must be 3.N"
for v in CMAKE_SHA256 NINJA_SHA256; do
  [[ "${!v:-}" =~ ^[a-f0-9]{64}$ ]] || fail "$v is empty. Run: bash scripts/resolve-locks.sh"
done
[[ "${AMDGPU_TARGETS:-}" == gfx906 ]] || fail "AMDGPU_TARGETS must be gfx906"

image="${IMAGE_TAG:-ollama-gfx906:${OLLAMA_VERSION}-r1}"
case "$image" in
  *xxdoman*|ollama/ollama*|docker.io/ollama/*|*ollama-mi50*) fail "refusing reference/stable image tag: $image" ;;
esac
if stable_image="$(docker container inspect -f '{{.Config.Image}}' ollama-mi50 2>/dev/null)"; then
  [[ "$image" != "$stable_image" ]] || fail "IMAGE_TAG equals the image of ollama-mi50"
fi

mkdir -p results
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
log="results/build-${stamp}.log"
echo "Building $image; log: $log"
docker buildx build --load --progress=plain --platform linux/amd64 \
  --build-arg "OFFICIAL_IMAGE=$OFFICIAL_IMAGE" \
  --build-arg "BUILDER_IMAGE=$BUILDER_IMAGE" \
  --build-arg "RUNTIME_IMAGE=$RUNTIME_IMAGE" \
  --build-arg "OLLAMA_VERSION=$OLLAMA_VERSION" \
  --build-arg "OLLAMA_COMMIT=$OLLAMA_COMMIT" \
  --build-arg "LLAMA_CPP_TAG=$LLAMA_CPP_TAG" \
  --build-arg "LLAMA_CPP_COMMIT=$LLAMA_CPP_COMMIT" \
  --build-arg "ROCM_VERSION=$ROCM_VERSION" \
  --build-arg "AMDGPU_TARGETS=$AMDGPU_TARGETS" \
  --build-arg "ROCM_LIBRARIES_COMMIT=$ROCM_LIBRARIES_COMMIT" \
  --build-arg "ROCBLAS_VERSION=$ROCBLAS_VERSION" \
  --build-arg "ROCBLAS_GPU_TARGETS=$ROCBLAS_GPU_TARGETS" \
  --build-arg "MSGPACK_CXX_COMMIT=$MSGPACK_CXX_COMMIT" \
  --build-arg "TENSILE_PYTHON_VERSION=$TENSILE_PYTHON_VERSION" \
  --build-arg "CMAKE_VERSION=$CMAKE_VERSION" \
  --build-arg "CMAKE_SHA256=$CMAKE_SHA256" \
  --build-arg "NINJA_VERSION=$NINJA_VERSION" \
  --build-arg "NINJA_SHA256=$NINJA_SHA256" \
  --build-arg "BUILD_JOBS=${BUILD_JOBS:-}" \
  --tag "$image" -f Dockerfile . 2>&1 | tee "$log"

# Record what was built so two builds can be compared file by file.
docker image inspect "$image" > "results/image-inspect-${stamp}.json"
docker run --rm --pull never --entrypoint cat "$image" /usr/share/ollama-gfx906/payload.sha256 \
  > "results/payload-${stamp}.sha256"
docker run --rm --pull never --entrypoint cat "$image" /usr/share/ollama-gfx906/rocblas.sha256 \
  > "results/rocblas-${stamp}.sha256"
printf '\nBuilt %s (%s)\nEvidence: %s, results/image-inspect-%s.json, results/payload-%s.sha256, results/rocblas-%s.sha256\n' \
  "$image" "$(docker image inspect -f '{{.Id}}' "$image")" "$log" "$stamp" "$stamp" "$stamp"
printf 'Next: bash scripts/run-experimental.sh\n'
