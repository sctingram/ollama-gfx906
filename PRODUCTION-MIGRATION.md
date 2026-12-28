# Controlled production migration: Ollama 0.40.26 + Qwen4 MTP depth 2

**PROPOSED ONLY — NOT EXECUTED OR APPROVED. PR #2 must remain draft pending procedure review and release gates.** All commands below are for a future operator-approved maintenance window on the Hermes/MI50 host. Do not execute during documentation review.

## Scope and non-negotiable safeguards

The safely reversible **first stage is a Hermes default-profile endpoint cutover**, not replacement of the original Docker container. Route Hermes to the already validated experimental `ollama-gfx906:0.40.26-r1` / `qwen4-mtp-2:experiment` on `http://127.0.0.1:11435/v1`; keep `ollama-mi50`, its `ollama_models` volume, and `127.0.0.1:11434` intact for instant route rollback. The test container is `ollama-gfx906-test` with separate volume `ollama_gfx906_models`. Both services share the MI50 VRAM; this requires a quiet, controlled maintenance window, not concurrent GPU work.

**Blocked separate change:** Recreating/replacing `ollama-mi50` on port 11434 requires its *actual* `docker inspect` launch configuration, devices, GPU group mappings, mounts, environment, network, restart policy, and gateway service supervisor. Those details are not in this repository. Never guess them; do not stop/remove production, delete/overwrite `ollama_models`, remap the test container to port 11434, or restore model-volume archives into a live service. Capture and review the real host configuration and write a separate approved procedure before any in-place container migration. `compose.yaml` still references the older 0.40.21 image and is **not** a production deployment recipe. `scripts/run-experimental.sh` refuses to overwrite an existing test container and should not be used for this cutover.

The proposed cutover does not create/pull/rebuild a model or image. Require the pre-existing experimental image ID, alias digest, `draft_num_predict=2`, and actual live MTP runner to match validated evidence. Stop if any assumption fails.

## Evidence and release gates

Operator-reported MI50 evidence: experimental `/api/version` returned `0.40.26`; `ollama ps` showed `qwen4-mtp-2:experiment` at context `262144` with `100% GPU` offload. The benchmark harness verifies live runner `--spec-type draft-mtp --spec-draft-n-max 2` instead of trusting only model names. Warm generation means for depth 2 vs 0 were 87.9644 vs 69.2156 tok/s at 512 tokens, and 82.7390 vs 67.3559 at 2048 (generation-only; not end-to-end latency). See `MTP-RESULTS.md` for conditions and baseline caveats. Reported synthetic quality checks passed 12/12 and extended workflow checks passed; raw artifacts remain on the MI50 host.

Hermes v1.0.7 `mtptest` CLI integration was operator-tested with `model.provider=custom`, alias `qwen4-mtp-2:experiment`, URL `http://127.0.0.1:11435/v1`, API mode `chat_completions`, context 262144. Text-only output passed; one terminal call was logged; a later sequential test logged **two separate** terminal completions, three API calls, `tool_turns=2`, and correct `echo` outputs, after which terminal was disabled. This does **not** validate production gateway/messaging, automatic reload, sustained load or recovery. Do not treat tests as production approval. Require documented gateway service-manager stop/restart/reload commands (not known in this repository), end-to-end message verification, approved latency/error thresholds, and a sustained observation interval before end-user traffic.

## Phase 0: read-only preflight (approved maintenance window only)

Run as the normal `hermes` account on the MI50 host, from the same shell throughout; use `sudo` for Docker as required on that host. Do not proceed while models are being modified, requests are in flight, or production is busy. Ensure `jq`, sufficient free disk, secure off-repo backup space, and an authorized quiesce/restart procedure are available. An empty `ollama ps` alone does not prove write-quiescence.

```bash
set -euo pipefail
umask 077
cd "$HOME/ollama-gfx906"
command -v jq >/dev/null
command -v hermes >/dev/null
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
```

Expect the original Hermes default profile to target `qwen4:35b-a3b` and `127.0.0.1:11434/v1` (previously displayed provider label `custom:Local (127.0.0.1:11434)`); experimental `mtptest` uses `provider=custom` and port 11435. Verify image IDs/model digest against the **actual** original validation artifacts. Abort if anything differs. Do not assume `custom:Local (...)` is a valid setting to *write*; Hermes v1.0.7 rejected that provider string in the experimental profile, whereas `custom` worked.

## Phase 1: backups of Ollama and Hermes (off repo; preserve secrets)

Create these before modifying Hermes. Back up Docker container *and* image metadata, save the current production image, preserve the existing `ollama_models` data, save the original Hermes config and `.env`, and preserve `mtptest` settings. The tar command must run only while the production model volume is **write-quiescent**, as verified by the site's maintenance procedure; otherwise stop. It is not a crash-consistent live snapshot. Inspect output and disk space. Never commit, paste or attach the backup directory to GitHub: `docker inspect` and `.env` may expose credentials. The image/model archives are emergency preserves, not a tested recipe to recreate the production container.

```bash
B="$HOME/ollama-migration-backups/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -m 700 -p "$B/ollama" "$B/hermes"
printf '%s\n' "$B" > "$HOME/ollama-migration-backups/LATEST"
sudo docker inspect ollama-mi50 > "$B/ollama/ollama-mi50.inspect.json"
sudo docker image inspect "$PROD_IMAGE_ID" > "$B/ollama/production-image.inspect.json"
sudo docker volume inspect ollama_models > "$B/ollama/ollama_models.inspect.json"
sudo docker inspect ollama-gfx906-test > "$B/ollama/experimental-container.inspect.json"
sudo docker image inspect "$VALIDATED_IMAGE_ID" > "$B/ollama/validated-image.inspect.json"
sudo docker image save -o "$B/ollama/production-image.tar" "$PROD_IMAGE_ID"
VOLUME_DIR="$(sudo docker volume inspect --format '{{.Mountpoint}}' ollama_models)"
test -d "$VOLUME_DIR"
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
printf 'PRIVATE BACKUP LOCATION: %s\n' "$B"
```

Review and securely retain the backup path, image metadata, checksums, original endpoint and authorized recovery contact. The default Hermes config must be restored from the backup, not reconstructed from an observed display label.

## Phase 2: target health before changing production routing

With production requests quiesced, test `mtptest` and the **live** experimental GPU runner. Do not equate alias config with an active MTP runner.

```bash
hermes -p mtptest -z 'Reply with exactly: MIGRATION_TARGET_OK'
sudo docker exec ollama-gfx906-test ollama ps
sudo docker top ollama-gfx906-test -eo pid,args | grep '[l]lama-server'
sudo docker top ollama-gfx906-test -eo pid,args | awk '/[l]lama-server/ && /--spec-type draft-mtp/ && /--spec-draft-n-max 2/ { n++ } END { exit (n == 1 ? 0 : 1) }'
hermes -p mtptest tools --summary
```

Expect `MIGRATION_TARGET_OK`, exactly one live depth-2 MTP runner, `qwen4-mtp-2:experiment` at context `262144` and `100% GPU` in `ollama ps`. Ensure the `mtptest` terminal tool remains disabled at rest. If those conditions fail, STOP and keep the original Hermes route.

## Phase 3: controlled default-Hermes CLI-profile endpoint cutover

Only after operator approval and successful backups, and once the gateway/messaging intake has been quiesced via its **locally verified** supervisor. This repository does not establish the actual service unit name or whether running gateway processes reload changed config. Do not invent `systemctl` or gateway restart commands, and do not expose live messaging traffic until the actual gateway routing has been verified after an approved reload. These commands change **only Hermes configuration**, not Docker production container, volume or port.

```bash
test -s "$B/hermes/config.yaml" && test -s "$B/ollama/production-image.tar"
hermes config set model.provider custom
hermes config set model.base_url http://127.0.0.1:11435/v1
hermes config set model.default qwen4-mtp-2:experiment
hermes config set model.api_mode chat_completions
hermes config set model.context_length 262144
hermes config set model.ollama_num_ctx 262144
hermes config get model
hermes -z 'Reply with exactly: HERMES_PRODUCTION_CUTOVER_OK'
curl -fsS --max-time 10 http://127.0.0.1:11434/api/version
curl -fsS --max-time 10 http://127.0.0.1:11435/api/version
sudo docker exec ollama-gfx906-test ollama ps
```

Expected: default Hermes model `qwen4-mtp-2:experiment`, provider `custom`, base URL `11435/v1`, both context fields `262144`, text reply `HERMES_PRODUCTION_CUTOVER_OK`, experimental runner `100% GPU`, original port `11434` still healthy. Any error, missing evidence, gateway misrouting, or performance regression means **immediate rollback**, below. A CLI pass does not authorize reconnecting messaging.

### Tool calling: isolated `mtptest` only, then disable

The original operator run already logged two distinct tool executions; this is the maintenance-window recheck. Terminal tool access is privileged. Never enable the default production Hermes profile's terminal merely for this test. Start with `mtptest` terminal disabled. On any interruption or failure, run the disable command immediately.

```bash
hermes -p mtptest tools enable terminal
hermes -p mtptest -z 'Use the terminal tool to execute these two commands separately and in order: (1) echo MTP_STEP_ONE and (2) echo MTP_STEP_TWO. Do not combine them into one command. Report both outputs.'
hermes -p mtptest tools disable terminal
hermes -p mtptest logs --since 10m | grep -E 'tool terminal completed|tool_turns=|API call #'
hermes -p mtptest tools --summary
```

Require **two separate** `tool terminal completed` log entries in the **same test session**, `tool_turns=2`, three model API calls, ordered correct outputs with zero exit codes; confirm terminal is disabled again. A claimed answer without logged executions is a failure. If tests fail or the command is interrupted, immediately run `hermes -p mtptest tools disable terminal` and rollback. Separately validate the actual production gateway's outbound model/URL and an approved benign end-to-end messaging exchange using the verified local service supervisor. Record errors, latency, MI50 memory use, and tool integrity throughout the **pre-approved** observation interval; thresholds are not yet defined in this repository.

## Phase 4: immediate rollback (route only; retain both containers and volumes)

On *any* failed health check, error, unexpected tool behavior, offload/memory issue, gateway misrouting, or prolonged interruption, restore the **exact original** default Hermes configuration and `.env` from the private backup. This should not require stopping or rebuilding `ollama-mi50` or restoring its volume.

```bash
set -euo pipefail
umask 077
B="$(cat "$HOME/ollama-migration-backups/LATEST")"
test -s "$B/hermes/config.yaml"
hermes -p mtptest tools disable terminal
cp -a "$B/hermes/config.yaml" "$HOME/.hermes/config.yaml"
if test -f "$B/hermes/default.env"; then
  HERMES_ENV_PATH="$(cat "$B/hermes/env-path.txt")"
  test -n "$HERMES_ENV_PATH"
  cp -a "$B/hermes/default.env" "$HERMES_ENV_PATH"
fi
hermes config get model
curl -fsS --max-time 10 http://127.0.0.1:11434/api/version
hermes -z 'Reply with exactly: HERMES_ROLLBACK_OK'
sudo docker inspect --format '{{.State.Running}}' ollama-mi50
```

Expect original `qwen4:35b-a3b`, former provider config and `11434/v1`, successful rollback CLI reply, healthy original API and Docker state `true`. If the approved gateway supervisor needs a reload/restart, perform the **site-verified** step and confirm the gateway has actually reconnected to 11434, then perform an end-to-end messaging smoke test *before* restoring traffic. If `ollama-mi50` unexpectedly stopped, inspect the cause first and, only with operator authorization, run `sudo docker start ollama-mi50` to reuse the original container's settings. Do not delete/recreate a container or untar into the live `ollama_models` volume; escalate for the separate disaster-recovery procedure if the original environment cannot be restored.

## Review / go-no-go

- [ ] Original and validated image IDs/digests, local loopback binding, separate model volume and `draft_num_predict=2` verified against host evidence.
- [ ] Secure, write-consistent backup of Ollama image/settings and Hermes config/settings/credentials checked; archives and checksums verified off GitHub.
- [ ] Window, request quiescence, gateway service owner/restart/reload commands, reviewer, rollback authority and escalation contact approved in the change ticket.
- [ ] Live MTP runner depth 2, 100% GPU offload, context 262144, Hermes text test and **two separate** logged tool executions pass; terminal disabled afterward.
- [ ] Actual gateway and messaging round trip, errors, latency, GPU memory and sustained observation interval have defined acceptance thresholds and pass.
- [ ] The old route `11434` and Hermes original config have a verified reversible recovery procedure.
- [ ] PR #2 documentation reviewed; **do not merge or mark ready** until the release decision and remaining evidence gates are recorded.

**Documentation-only preparation is not production deployment. No production Docker or Hermes command has been executed by this GitHub change.**