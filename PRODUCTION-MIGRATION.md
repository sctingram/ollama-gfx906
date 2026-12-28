# Controlled production migration: Ollama 0.40.26 + Qwen4 MTP depth 2

**PROPOSED ONLY — NOT EXECUTED OR APPROVED. PR #2 remains draft.** This is an operator runbook for a future approved maintenance window on the Hermes/MI50 host, not permission to execute it. Each phase below is independently executable in a new shell; no shell variable from an earlier phase is required.

## Scope and safeguards

The first reversible step is a **Hermes default-profile endpoint cutover**, not a replacement of the original Docker container. The proposed route is Hermes → `http://127.0.0.1:11435/v1` → `ollama-gfx906-test` (`ollama-gfx906:0.40.26-r1`, `qwen4-mtp-2:experiment`, MTP depth 2). Keep `ollama-mi50`, port `127.0.0.1:11434`, and its `ollama_models` volume intact as the rollback route. The experimental container uses separate `ollama_gfx906_models`. Both containers share MI50 VRAM; require a quiet, controlled window without concurrent GPU work. Do not remove containers/images, overwrite volumes, change production Docker networking, or change the original 11434 binding.

**Blocked separate change:** Replacing `ollama-mi50` in place requires the *actual* production `docker inspect` launch configuration, devices, GPU group mappings, mounts, environment, network, restart policy, and an independently reviewed deployment procedure. None of that is established by this runbook. `compose.yaml` still references 0.40.21 and is not a production recipe; `scripts/run-experimental.sh` is not a cutover recipe. Do not restore archives into a live model volume or guess production container flags.

The cutover reuses the existing validated experimental image and model; do not pull, rebuild or recreate either. The real image ID/model digest and live `--spec-type draft-mtp --spec-draft-n-max 2` runner must match the host's validation evidence before proceeding.

## Evidence and remaining gates

Operator-reported MI50 experimental evidence: Ollama `/api/version` was `0.40.26`; `ollama ps` showed `qwen4-mtp-2:experiment`, 262144 context, 100% GPU. Warm generation means for MTP depth 2 vs depth 0 were 87.9644 vs 69.2156 tok/s at 512 tokens and 82.7390 vs 67.3559 at 2048 tokens (generation-only, **not** end-to-end latency). Reported native `/api/chat` synthetic quality checks passed 12/12, and extended synthetic workflows passed; raw evidence remains on the MI50 host. See `MTP-RESULTS.md` for conditions and baseline caveats.

Hermes v1.0.7 `mtptest` CLI integration was operator-tested using `model.provider=custom`, `model.default=qwen4-mtp-2:experiment`, `model.base_url=http://127.0.0.1:11435/v1`, API mode `chat_completions`, and context 262144. Text-only output passed; one terminal call was logged and a later sequential test logged **two separate** terminal completions, three API calls, `tool_turns=2`, and correct ordered `echo` outputs. The experimental terminal toolset was disabled afterward. This is not validation of the production gateway/message path, automatic reload, sustained stability or rollback. Require approved latency/error thresholds, a defined observation interval and end-to-end messaging verification before real traffic.

### Verified host gateway service (operator-provided read-only evidence, 2026-12-28)

The gateway is the **user systemd** unit `hermes-gateway.service` at `/home/hermes/.config/systemd/user/hermes-gateway.service`, running `hermes gateway run` with `HERMES_HOME=/home/hermes/.hermes` and `HERMES_SUPERVISED_CHILD=1`. The operator-provided unit reported `Type=simple`, `Restart=always`, `RestartSec=5`, `ExecReload=/bin/kill -USR1 $MAINPID` and `TimeoutStopSec=70`. The unit and its running status were observed, but **model-config reload via SIGUSR1 was not verified**. Use a controlled `systemctl --user restart hermes-gateway.service` during an approved window; do not substitute `reload` or `sudo systemctl` and do not interpret `is-active` as evidence of successful messaging. Messaging intake must be quiesced via a separately approved application procedure before restart.

At **08:40:50 on 2026-12-28**, the gateway journal showed `Unknown provider 'custom:local (127.0.0.1:11435)'` for a session named `agent:mtptest:...`. That was the **previously corrected invalid experimental `mtptest` provider name**, not evidence of a new production endpoint failure. The valid provider setting is `custom`; after it was set, `mtptest` CLI text/tool tests succeeded. The display label `custom:Local (...)` is not a valid value to write. This journal event does not establish a successful gateway message-path test.

## Phase 0 — read-only preflight (approved maintenance window only)

Run as the `hermes` account on the MI50 host; use `sudo` for Docker where required. Before proceeding, verify requests are quiesced, models are not being changed, and a gateway messaging-quiescence procedure and rollback owner are approved. An empty `ollama ps` is not proof of write-quiescence. The root filesystem previously had **42 GB free** while the production model volume was approximately **106 GB**: never place the full backup on root. Verify that `/mnt/ollama` is separately mounted and has sufficient free NVMe capacity.

```bash
set -euo pipefail
umask 077
cd "$HOME/ollama-gfx906"
command -v jq >/dev/null
command -v hermes >/dev/null
test -d /mnt/ollama
findmnt -T /mnt/ollama
test "$(stat -c %d /mnt/ollama)" != "$(stat -c %d /)" || { echo 'NVMe not mounted separately; STOP' >&2; exit 1; }
test -w /mnt/ollama || { echo 'Backup destination not writable; STOP' >&2; exit 1; }
df -h /mnt/ollama /
sudo docker inspect ollama-mi50 >/dev/null
sudo docker inspect ollama-gfx906-test >/dev/null
sudo docker volume inspect ollama_models >/dev/null
sudo docker volume inspect ollama_gfx906_models >/dev/null
PROD_IMAGE_ID="$(sudo docker inspect --format '{{.Image}}' ollama-mi50)"
TEST_IMAGE_ID="$(sudo docker inspect --format '{{.Image}}' ollama-gfx906-test)"
VALIDATED_IMAGE_ID="$(sudo docker image inspect --format '{{.Id}}' ollama-gfx906:0.40.26-r1)"
test "$TEST_IMAGE_ID" = "$VALIDATED_IMAGE_ID" || { echo 'Unexpected test image; STOP' >&2; exit 1; }
sudo docker inspect ollama-mi50 | jq -e '.[0].State.Running and any(.[0].Mounts[]; .Name == "ollama_models")' >/dev/null
sudo docker inspect ollama-gfx906-test | jq -e '.[0].State.Running and any(.[0].Mounts[]; .Name == "ollama_gfx906_models" and .Destination == "/models")' >/dev/null
sudo docker inspect ollama-gfx906-test | jq -e 'any(.[0].NetworkSettings.Ports["11434/tcp"][]; .HostIp == "127.0.0.1" and .HostPort == "11435")' >/dev/null
sudo docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}'
sudo docker exec ollama-mi50 ollama ps
sudo docker exec ollama-gfx906-test ollama ps
curl -fsS --max-time 10 http://127.0.0.1:11434/api/version
curl -fsS --max-time 10 http://127.0.0.1:11435/api/version | jq -e '.version == "0.40.26"'
curl -fsS --max-time 10 http://127.0.0.1:11435/api/tags | jq -e 'any(.models[]; .name == "qwen4-mtp-2:experiment")'
sudo docker exec ollama-gfx906-test ollama show --modelfile qwen4-mtp-2:experiment | grep -Ei 'draft_num_predict[[:space:]]+2'
hermes config get model
hermes -p mtptest config get model
hermes -p mtptest tools --summary
systemctl --user cat hermes-gateway.service --no-pager
systemctl --user is-active hermes-gateway.service
```

Expect the default Hermes profile to use `qwen4:35b-a3b` and `127.0.0.1:11434/v1`; experimental `mtptest` must use provider `custom` and 11435. Verify image IDs/digests against **actual** validation artifacts, not only tags or names. Stop on any mismatch. Do not write the observed provider display label `custom:Local (...)` to configuration.

## Phase 1 — NVMe backups of Ollama and Hermes (off repo; preserve secrets)

**Backup location: `/mnt/ollama/migration-backups`**, never `$HOME/ollama-migration-backups`. Before running the commands, independently verify production model-volume **write-quiescence** using the approved host procedure. This tar archive is not a consistent snapshot if writes are occurring. The code checks NVMe device separation and estimates free space using volume size, image size and 10 GiB extra headroom; those estimates are not a guarantee of exported image size. Confirm capacity and monitor growth. Backups on the same NVMe protect against a bad cutover, **not** device failure. `docker inspect`, `.env` and configs can contain secrets: keep all backups private and never attach/commit them to GitHub.

```bash
set -euo pipefail
umask 077
test -d /mnt/ollama
test "$(stat -c %d /mnt/ollama)" != "$(stat -c %d /)" || { echo 'NVMe not mounted separately; STOP' >&2; exit 1; }
test -w /mnt/ollama
PROD_IMAGE_ID="$(sudo docker inspect --format '{{.Image}}' ollama-mi50)"
VALIDATED_IMAGE_ID="$(sudo docker image inspect --format '{{.Id}}' ollama-gfx906:0.40.26-r1)"
VOLUME_DIR="$(sudo docker volume inspect --format '{{.Mountpoint}}' ollama_models)"
test -d "$VOLUME_DIR"
sudo du -sh "$VOLUME_DIR"
df -h /mnt/ollama
MODEL_BYTES="$(sudo du -sb "$VOLUME_DIR" | awk '{print $1}')"
IMAGE_BYTES="$(sudo docker image inspect --format '{{.Size}}' "$PROD_IMAGE_ID")"
AVAILABLE_BYTES="$(df -PB1 /mnt/ollama | awk 'NR==2 {print $4}')"
test "$AVAILABLE_BYTES" -gt "$((MODEL_BYTES + IMAGE_BYTES + 10 * 1024 * 1024 * 1024))" || { echo 'Insufficient NVMe capacity + headroom; STOP' >&2; exit 1; }
# STOP unless production model volume write-quiescence has been independently verified.
mkdir -m 700 -p /mnt/ollama/migration-backups
B="/mnt/ollama/migration-backups/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -m 700 -p "$B/ollama" "$B/hermes"
sudo docker inspect ollama-mi50 > "$B/ollama/ollama-mi50.inspect.json"
sudo docker image inspect "$PROD_IMAGE_ID" > "$B/ollama/production-image.inspect.json"
sudo docker volume inspect ollama_models > "$B/ollama/ollama_models.inspect.json"
sudo docker inspect ollama-gfx906-test > "$B/ollama/experimental-container.inspect.json"
sudo docker image inspect "$VALIDATED_IMAGE_ID" > "$B/ollama/validated-image.inspect.json"
sudo docker image save -o "$B/ollama/production-image.tar" "$PROD_IMAGE_ID"
sudo tar --one-file-system -C "$VOLUME_DIR" -cpf "$B/ollama/ollama_models.tar" .
test -s "$B/ollama/production-image.tar" && test -s "$B/ollama/ollama_models.tar"
test -f "$HOME/.hermes/config.yaml"
cp -a "$HOME/.hermes/config.yaml" "$B/hermes/config.yaml"
HERMES_ENV_PATH="$(hermes config env-path)"
printf '%s\n' "$HERMES_ENV_PATH" > "$B/hermes/env-path.txt"
if test -f "$HERMES_ENV_PATH"; then cp -a "$HERMES_ENV_PATH" "$B/hermes/default.env"; fi
if test -f "$HOME/.hermes/profiles/mtptest/config.yaml"; then cp -a "$HOME/.hermes/profiles/mtptest/config.yaml" "$B/hermes/mtptest-config.yaml"; fi
if test -f "$HOME/.hermes/profiles/mtptest/.env"; then cp -a "$HOME/.hermes/profiles/mtptest/.env" "$B/hermes/mtptest.env"; fi
hermes config get model > "$B/hermes/model-before.txt"
hermes tools --summary > "$B/hermes/tools-before.txt"
sudo chown -R "$(id -u):$(id -g)" "$B"
chmod -R go-rwx "$B"
sha256sum "$B/ollama/production-image.tar" "$B/ollama/ollama_models.tar" > "$B/ollama/backup-sha256.txt"
(cd "$B/ollama" && sha256sum -c backup-sha256.txt)
printf '%s\n' "$B" > /mnt/ollama/migration-backups/LATEST.tmp
mv -f /mnt/ollama/migration-backups/LATEST.tmp /mnt/ollama/migration-backups/LATEST
printf 'PRIVATE BACKUP LOCATION: %s\n' "$B"
```

Securely record the validated backup location, original route, checksum verification, and recovery owner. Restore default Hermes settings from the actual private copy, never reconstructed from a displayed provider label. The image and volume archives are emergency preserves, not a tested recipe for recreating production Docker.

## Phase 2 — target health (self-contained)

Production traffic must still be quiesced. Verify the live target, not just its alias configuration.

```bash
set -euo pipefail
hermes -p mtptest -z 'Reply with exactly: MIGRATION_TARGET_OK'
sudo docker exec ollama-gfx906-test ollama ps
sudo docker top ollama-gfx906-test -eo pid,args | grep '[l]lama-server'
sudo docker top ollama-gfx906-test -eo pid,args | awk '/[l]lama-server/ && /--spec-type draft-mtp/ && /--spec-draft-n-max 2/ { n++ } END { exit (n == 1 ? 0 : 1) }'
hermes -p mtptest tools --summary
```

Expect `MIGRATION_TARGET_OK`, exactly one live depth-2 MTP runner, 262144 context and 100% GPU, with `mtptest` terminal disabled at rest. If anything fails, stop; leave default Hermes on 11434.

## Phase 3 — Hermes route cutover + controlled gateway restart

**Run only with approved change window, independently quiesced messaging intake, and successful NVMe backups.** Changing user-level Hermes config alone does not prove the already-running gateway adopted it. `ExecReload`/SIGUSR1 is not a verified model-config reload mechanism. Use the operator-identified user systemd service, restart explicitly, confirm process and logs, then perform an approved benign end-to-end messaging smoke test with intake still controlled. Do not reconnect real traffic based on CLI or `is-active` alone.

```bash
set -euo pipefail
umask 077
test -d /mnt/ollama
test "$(stat -c %d /mnt/ollama)" != "$(stat -c %d /)" || { echo 'NVMe not mounted separately; STOP' >&2; exit 1; }
B="$(cat /mnt/ollama/migration-backups/LATEST)"
case "$B" in /mnt/ollama/migration-backups/*) ;; *) echo 'Unexpected backup location; STOP' >&2; exit 1 ;; esac
test -s "$B/hermes/config.yaml" && test -s "$B/ollama/production-image.tar"
test -s "$B/ollama/ollama_models.tar" && test -s "$B/ollama/backup-sha256.txt"
(cd "$B/ollama" && sha256sum -c backup-sha256.txt)
systemctl --user is-active --quiet hermes-gateway.service
systemctl --user status hermes-gateway.service --no-pager
# STOP unless gateway/messaging intake is quiesced under approved procedure.
hermes config set model.provider custom
hermes config set model.base_url http://127.0.0.1:11435/v1
hermes config set model.default qwen4-mtp-2:experiment
hermes config set model.api_mode chat_completions
hermes config set model.context_length 262144
hermes config set model.ollama_num_ctx 262144
hermes config get model
hermes -z 'Reply with exactly: HERMES_PRODUCTION_CUTOVER_OK'
systemctl --user restart hermes-gateway.service
systemctl --user is-active --quiet hermes-gateway.service
systemctl --user status hermes-gateway.service --no-pager
systemctl --user show hermes-gateway.service -p ActiveState -p SubState -p MainPID
journalctl --user -u hermes-gateway.service --since '5 minutes ago' --no-pager -n 80
curl -fsS --max-time 10 http://127.0.0.1:11434/api/version
curl -fsS --max-time 10 http://127.0.0.1:11435/api/version
sudo docker exec ollama-gfx906-test ollama ps
```

Expected: default model `qwen4-mtp-2:experiment`, provider `custom`, 11435/v1, both context fields 262144, successful CLI reply, healthy original 11434 API, GPU offloading, gateway `ActiveState=active` and nonzero `MainPID`, with no new relevant journal errors. **These commands prove process/CLI health, not gateway-to-model routing.** With intake still quiesced, verify a controlled benign end-to-end gateway/messaging request, confirm by safe logging/telemetry that the *gateway* used the intended 11435 model route, and check latency/error and GPU memory against preapproved thresholds. If any step fails after config mutation, leave traffic quiesced and execute Phase 4 immediately. A CLI pass or `is-active` is not a go decision.

### Optional experimental `mtptest` tool recheck (never enable terminal for default profile)

```bash
set -euo pipefail
(
  set -euo pipefail
  trap 'hermes -p mtptest tools disable terminal' EXIT
  hermes -p mtptest tools enable terminal
  hermes -p mtptest -z 'Use the terminal tool to execute these two commands separately and in order: (1) echo MTP_STEP_ONE and (2) echo MTP_STEP_TWO. Do not combine them into one command. Report both outputs.'
  hermes -p mtptest logs --since 10m | grep -E 'tool terminal completed|tool_turns=|API call #'
)
hermes -p mtptest tools --summary
```

Require two distinct completed terminal tool executions in the same test session, `tool_turns=2`, three model API calls, correct ordered command outputs and exit 0, and terminal disabled again. A claimed answer without logs is not enough. The EXIT trap attempts cleanup on normal or failed exit. If killed or cleanup fails, immediately run `hermes -p mtptest tools disable terminal` separately and verify; rollback on failure. This test does **not** replace gateway/messaging verification.

## Phase 4 — immediate route rollback + gateway restart verification

On unexpected errors, offload/memory issues, misrouting, tool failures or interrupted cutover, keep gateway intake quiesced. Restore the **exact** default Hermes configuration and saved `.env`, restart the verified user service, validate the original 11434 route and the real message path. Do not stop/recreate production Ollama or untar into its live model volume.

```bash
set -euo pipefail
umask 077
test -d /mnt/ollama
test "$(stat -c %d /mnt/ollama)" != "$(stat -c %d /)" || { echo 'NVMe not mounted separately; STOP' >&2; exit 1; }
B="$(cat /mnt/ollama/migration-backups/LATEST)"
case "$B" in /mnt/ollama/migration-backups/*) ;; *) echo 'Unexpected backup location; STOP' >&2; exit 1 ;; esac
test -s "$B/hermes/config.yaml"
hermes -p mtptest tools disable terminal || echo 'WARNING: mtptest terminal disable failed; verify and escalate after route restoration' >&2
systemctl --user status hermes-gateway.service --no-pager || true
# Keep messaging intake quiesced during restoration and service restart.
cp -a "$B/hermes/config.yaml" "$HOME/.hermes/config.yaml"
if test -f "$B/hermes/default.env"; then
  HERMES_ENV_PATH="$(cat "$B/hermes/env-path.txt")"
  test -n "$HERMES_ENV_PATH"
  cp -a "$B/hermes/default.env" "$HERMES_ENV_PATH"
fi
systemctl --user restart hermes-gateway.service
systemctl --user is-active --quiet hermes-gateway.service
systemctl --user status hermes-gateway.service --no-pager
systemctl --user show hermes-gateway.service -p ActiveState -p SubState -p MainPID
journalctl --user -u hermes-gateway.service --since '5 minutes ago' --no-pager -n 80
hermes config get model
curl -fsS --max-time 10 http://127.0.0.1:11434/api/version
hermes -z 'Reply with exactly: HERMES_ROLLBACK_OK'
sudo docker inspect --format '{{.State.Running}}' ollama-mi50
```

Expect original `qwen4:35b-a3b`, original provider config and 11434/v1, a passing CLI reply, original Docker state `true`, healthy original API, gateway `active` and nonzero `MainPID`, and no new related journal errors. Confirm by safe telemetry that the **gateway's** actual model route is 11434 and complete an approved benign end-to-end messaging test **before** restoring traffic. `is-active` alone does not prove recovery. If the service restart or recovery tests fail, keep intake quiesced and escalate; do not declare success. If the original container unexpectedly stopped, inspect the cause and obtain operator approval before `sudo docker start ollama-mi50` (reuses existing container settings). Do not delete/recreate containers or restore the model archive into a live volume.

## Review / go-no-go

- [ ] Image IDs/model digest, 11435 loopback binding, isolated volumes and live depth-2 runner match the real host evidence.
- [ ] NVMe is mounted separately from `/`, is writable and has enough free capacity; write-quiescent backup under `/mnt/ollama/migration-backups` is checked and privately retained, with archive checksums verified.
- [ ] Approved maintenance window, request/messaging quiescence, user-systemd restart procedure, change owner, rollback authority and escalation contact documented; do not rely on unverified SIGUSR1 model-config reload.
- [ ] MTP depth 2, 100% GPU, 262144 context, CLI reply and two separately logged tool calls verified; terminal disabled afterward.
- [ ] Real gateway/messaging route tested end-to-end against agreed latency/error, GPU memory and sustained observation thresholds.
- [ ] Rollback tested/approved for restored default profile, original 11434 endpoint, gateway restart, journal, model route, and messaging delivery.
- [ ] PR #2 remains **draft** and is **not merged or marked ready** until release gates and approval are recorded.

**Documentation-only preparation is not production deployment. No production Ollama or Hermes change is authorized by this PR update.**