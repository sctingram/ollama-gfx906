#!/usr/bin/env bash
# Start the isolated test server. Creates only ollama-gfx906-test and the
# ollama_gfx906_models volume; never stops, removes or edits anything else.
set -Eeuo pipefail
image="${IMAGE_TAG:-ollama-gfx906:0.40.21-r1}"
container=ollama-gfx906-test
volume=ollama_gfx906_models
port=11435
fail() { echo "ERROR: $*" >&2; exit 1; }

[[ "$volume" != ollama_models && "$container" != ollama-mi50 && "$port" != 11434 ]] || fail 'isolation constants were changed'
docker image inspect "$image" >/dev/null 2>&1 \
  || fail "image $image not found locally; build it with: bash scripts/build.sh"
case "$image" in *xxdoman*|*ollama-mi50*) fail "refusing to run reference image $image" ;; esac
if docker container inspect "$container" >/dev/null 2>&1; then
  fail "container $container already exists; nothing changed (see README: Rollback and cleanup)"
fi
if [[ -n "$(docker ps -q --filter "publish=${port}")" ]] \
   || { command -v ss >/dev/null && ss -Hltn "sport = :${port}" | grep -q .; }; then
  fail "port ${port} is already in use"
fi
if docker ps --format '{{.Names}}' | grep -Fxq ollama-mi50; then
  echo 'ollama-mi50 is running and will not be touched. Both servers share the MI50 VRAM: test only while it is idle.'
fi

# Root in the container can open the devices anyway; matching the host groups
# keeps this working if the image ever runs as a non-root user.
declare -A gids=()
for dev in /dev/kfd /dev/dri/renderD*; do
  [[ -e "$dev" ]] && gids["$(stat -c %g "$dev")"]=1
done
group_args=()
for g in "${!gids[@]}"; do group_args+=(--group-add "$g"); done

docker volume create "$volume" >/dev/null
docker run -d --pull never --name "$container" --restart=no \
  --device=/dev/kfd --device=/dev/dri \
  "${group_args[@]}" \
  --mount "type=volume,source=${volume},target=/models" \
  -p "127.0.0.1:${port}:11434" \
  "$image"
printf 'Experimental Ollama: http://127.0.0.1:%s (stable stays on 127.0.0.1:11434)\n' "$port"
