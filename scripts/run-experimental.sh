#!/usr/bin/env bash
set -Eeuo pipefail
image="${IMAGE_TAG:-ollama-gfx906:0.40.21-r1}"
container=ollama-gfx906-test
volume=ollama_gfx906_models
port=11435
if docker container inspect "$container" >/dev/null 2>&1; then
  echo "Container $container already exists. No action taken." >&2; exit 1
fi
if docker ps --format '{{.Names}}' | grep -Fxq ollama-mi50; then
  echo 'Stable ollama-mi50 detected; it will not be changed. Both containers share GPU memory; test only when stable work is idle.'
fi
# Create only the dedicated experimental volume; never mount ollama_models.
docker volume create "$volume" >/dev/null
docker run -d --name "$container" --restart=no \
  --device=/dev/kfd --device=/dev/dri \
  --group-add 991 \
  --mount "type=volume,source=$volume,target=/models" \
  -p "127.0.0.1:${port}:11434" \
  "$image"
printf 'Experimental Ollama: http://127.0.0.1:%s\n' "$port"
