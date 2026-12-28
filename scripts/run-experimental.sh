#!/usr/bin/env bash
# Experimental-only container: production container, volume, port and Hermes untouched.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
source versions.lock
image="${IMAGE_TAG:-ollama-gfx906:${OLLAMA_VERSION}-r1}"
container=ollama-gfx906-test
volume=ollama_gfx906_models
port=11435
cache="${EXPERIMENT_KV_CACHE_TYPE:-q4_0}"
fail() { echo "ERROR: $*" >&2; exit 1; }
case "$cache" in q4_0|q8_0|f16) ;; *) fail "Unsupported EXPERIMENT_KV_CACHE_TYPE: $cache" ;; esac
[[ "$volume" != ollama_models && "$container" != ollama-mi50 && "$port" != 11434 ]] || fail 'isolation constants changed'
docker image inspect "$image" >/dev/null 2>&1 || fail "image $image not found locally; build first"
case "$image" in *xxdoman*|*ollama-mi50*|ollama/ollama*|docker.io/ollama/*) fail "refusing reference/stable image $image" ;; esac
if docker container inspect "$container" >/dev/null 2>&1; then fail "container $container already exists; nothing changed"; fi
if [[ -n "$(docker ps -q --filter "publish=${port}")" ]] || { command -v ss >/dev/null && ss -Hltn "sport = :${port}" | grep -q .; }; then fail "port ${port} is already in use"; fi
if docker ps --format '{{.Names}}' | grep -Fxq ollama-mi50; then echo 'Production ollama-mi50 remains untouched. Test MI50 only while it is idle.'; fi
declare -A gids=()
for dev in /dev/kfd /dev/dri/renderD*; do [[ -e "$dev" ]] && gids["$(stat -c %g "$dev")"]=1; done
group_args=()
for g in "${!gids[@]}"; do group_args+=(--group-add "$g"); done
docker volume create "$volume" >/dev/null
docker run -d --pull never --name "$container" --restart=no \
  --device=/dev/kfd --device=/dev/dri "${group_args[@]}" \
  --mount "type=volume,source=${volume},target=/models" \
  -e "OLLAMA_KV_CACHE_TYPE=$cache" \
  -p "127.0.0.1:${port}:11434" "$image"
printf 'Experimental Ollama http://127.0.0.1:%s; KV cache=%s. Production unchanged.\n' "$port" "$cache"
