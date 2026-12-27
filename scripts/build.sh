#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
[[ -f versions.lock ]] || { echo 'Missing versions.lock. Run scripts/resolve-locks.sh on a networked Docker host.' >&2; exit 1; }
# Resolve only local, explicitly reviewed lock metadata.
# shellcheck source=/dev/null
source versions.lock
: "${OFFICIAL_IMAGE:?}" "${ROCM_IMAGE:?}" "${OLLAMA_COMMIT:?}" "${ROCBLAS_COMMIT:?}"
for image in "$OFFICIAL_IMAGE" "$ROCM_IMAGE"; do
  [[ "$image" =~ @sha256:[a-f0-9]{64}$ ]] || { echo "Image must be digest-locked: $image" >&2; exit 1; }
done
for sha in "$OLLAMA_COMMIT" "$ROCBLAS_COMMIT"; do
  [[ "$sha" =~ ^[a-f0-9]{40}$ ]] || { echo "Source commit must be a full git SHA: $sha" >&2; exit 1; }
done
image="${IMAGE_TAG:-ollama-gfx906:0.40.21-r1}"
[[ "$image" != *xxdoman* && "$image" != 'ollama/ollama'* ]] || { echo 'Refusing to overwrite a reference image tag' >&2; exit 1; }
# No live container, host mount, model volume, or Hermes settings are accessed.
docker buildx build --load --progress=plain --platform linux/amd64 \
  --build-arg "OFFICIAL_IMAGE=$OFFICIAL_IMAGE" \
  --build-arg "ROCM_IMAGE=$ROCM_IMAGE" \
  --build-arg "OLLAMA_COMMIT=$OLLAMA_COMMIT" \
  --build-arg "ROCBLAS_COMMIT=$ROCBLAS_COMMIT" \
  --tag "$image" -f Dockerfile .
printf '\nBuilt %s. Run scripts/run-experimental.sh to start the isolated service.\n' "$image"
