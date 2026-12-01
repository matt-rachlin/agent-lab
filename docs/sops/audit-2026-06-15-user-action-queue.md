---
doc_id: sop-audit-2026-06-15-user-action-queue
title: SOP — 2026-06-15 audit, user-action queue
kind: sop
status: active
authored: 2026-06-15
last_verified: 2026-07-13
zone: lab
owner: m
created: '2026-06-15'
last_updated: 2026-07-13
depends_on:
- kind: doc
  target: adr-012-agent-runtime-deployment
- kind: doc
  target: adr-015-sglang-serving
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: exp-016d-constraint-v0-3-held-out
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: doc
  target: f-019-bfcl-perturbed-twin-contamination
- kind: doc
  target: exp-013
- kind: code
  target: conf/sweep/constraint-gate-v1-n16-c.yaml
- kind: code
  target: conf/sweep/ft-eval-bfcl-n8.yaml
- kind: code
  target: conf/sweep/ft-eval-brutal-n8.yaml
- kind: code
  target: conf/sweep/ft-eval-hard-n8.yaml
- kind: code
  target: packages/lab-cli/src/lab/models/register.py
- kind: code
  target: scripts/audit-P7.1-hf-cache-prune.sh
- kind: code
  target: scripts/audit-P7.5-archive-sibling-dirs.sh
- kind: code
  target: scripts/bfcl_perturbed_twin.py
- kind: code
  target: scripts/pii_memorization_probe.py
- kind: code
  target: scripts/pin-compose-digests.sh
---

# 2026-06-15 audit — user-action queue

Items the audit remediation could not execute autonomously because they
need (a) sudo / systemd, (b) irreversible deletes, (c) GPU time, or
(d) coordination with the active SGLang spike.

All items are referenced from `_audit/20260615T164700Z/PLAN.md`.

## Now — sudo / systemd

### P0.2.a — Bind Ollama to loopback

```bash
sudo install -d /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/override.conf >/dev/null <<'EOF'
[Service]
Environment=
Environment="OLLAMA_HOST=127.0.0.1:11434"
EOF
sudo systemctl daemon-reload
sudo systemctl restart ollama
ss -tln | grep 11434   # expect: 127.0.0.1:11434 only
```

Pre-flip check: `ss -tne | grep ':11434'` should show NO foreign ESTABLISHED
connections; if any are from tailnet peers (iphone171, mlt), confirm with
them first.

### P0.2.b — Bind MLflow to loopback

Find the MLflow launcher (`systemctl list-units '*mlflow*'` or
`services/compose.yml`). Add `--host 127.0.0.1` to the `mlflow server`
command. If containerized, change the port publish to
`127.0.0.1:5050:5050`. Restart and verify with `ss -tln | grep 5050`.

### P0.2.c — Postgres listen_addresses (deferred — POST-SPIKE)

See Phase 8.2 below — this restart can drop MLflow + LiteLLM container
connections. Coordinate with SGLang-spike completion first.

### P7.4 — Install lab-tmpwatch timer

Units written to `services/lab-tmpwatch.{service,timer}`. Install:

```bash
just install-tmpwatch-timer
```

(or manually via `install -D -m 0644 ...` per the recipe).

## Now — storage cleanup (irreversible)

### P7.1 — HF cache prune

Helper at `scripts/audit-P7.1-hf-cache-prune.sh`.

```bash
./scripts/audit-P7.1-hf-cache-prune.sh                # dry-run, expect ~180 GB candidates
# After confirming with Corporeal/Blender owners:
./scripts/audit-P7.1-hf-cache-prune.sh --apply
```

### P7.2 — FT-out archive to MinIO + prune locally

Manual sequence per `_audit/20260615T164700Z/fixes/A5-infra-compute.md` §A5-H2:

```bash
# Verify suspected mislabel
file /data/lab/ft/out/gguf_q4_k_m/*.safetensors 2>/dev/null

# Verify what ollama actually loads
grep -rEn "ft-toolcall|qwen3-4b-toolcall" ~/.ollama /data/lab/code/conf

# Archive to MinIO
mc alias set lab http://localhost:9000 "$LAB_S3_ACCESS_KEY" "$LAB_S3_SECRET_KEY"
mc cp --recursive /data/lab/ft/out/merged_fp16/         lab/mlflow/ft-artifacts/EXP-013/merged_fp16/
mc cp           /data/lab/ft/out/qwen3-4b-toolcall-f16.gguf  lab/mlflow/ft-artifacts/EXP-013/
mc cp           /data/lab/ft/out/qwen3-4b-toolcall-q8_0.gguf lab/mlflow/ft-artifacts/EXP-013/

# After verifying archives, prune locally
rm -rf /data/lab/ft/out/merged_fp16/
rm /data/lab/ft/out/qwen3-4b-toolcall-f16.gguf
rm /data/lab/ft/out/qwen3-4b-toolcall-q8_0.gguf
# KEEP: qwen3-4b-toolcall-q4_k_m.gguf + checkpoints/*

du -sh /data/lab/ft/out/   # expect ~3 GB after prune
```

### P7.3 — Podman overlay inspect + prune

Run from user's interactive shell (audit shell had no rootless podman access):

```bash
podman system df -v
podman images --format "{{.Repository}}:{{.Tag}} {{.Size}} {{.Created}}" | sort -k2 -h | tail -30
podman ps -a

# If RECLAIMABLE > 50%:
podman image prune -a
podman container prune --filter "until=168h"   # 7 days
# Do NOT use --volumes unattended.
```

### P7.5 — Archive abandoned sibling lab dirs

Helper at `scripts/audit-P7.5-archive-sibling-dirs.sh`.

```bash
./scripts/audit-P7.5-archive-sibling-dirs.sh             # dry-run
./scripts/audit-P7.5-archive-sibling-dirs.sh --apply     # archives bridge-v0 + perception
```

The REVIEW_REQUIRED set (gui, memdom, askdom, harbor-agents, grounding)
needs hand review — the helper never archives them.

### P7.6 — One-time FT backup

See `docs/sops/data-policy.md` for the destination decision tree, then:

```bash
rsync -av --progress /data/lab/ft/out/ <destination>/
```

## Soon — GPU runs (Phase 5)

These re-runs validate the demoted findings under the fixed scoreboard
+ glm-5.1 judges + held-out suites authored by the audit. Wall-clock
estimates assume the SGLang spike isn't holding the GPU.

### P5.1 — EXP-013-R1/R2/R3 at N≥8

Sweep configs already exist:

```bash
lab sweep run conf/sweep/ft-eval-bfcl-n8.yaml      # EXP-013-R1
lab sweep run conf/sweep/ft-eval-brutal-n8.yaml    # EXP-013-R2
lab sweep run conf/sweep/ft-eval-hard-n8.yaml      # EXP-013-R3
```

### P5.2 — EXP-016d (constraint v0.3 held-out re-eval)

Pre-reg at `docs/exp/EXP-016d-constraint-v0.3-held-out.md`. Author the
sweep YAML by pattern-matching `conf/sweep/constraint-gate-v1-n16-c.yaml`
but pointed at `tasks/pbs-agent-constraint-v0.3/`.

### P5.3 — EXP-019 (gemma4-12b drives steward end-to-end)

Pre-reg at `docs/exp/EXP-019-gemma4-12b-drives-steward.md`. Integration
work required first (wiring gemma4-12b into the steward workflow via
ADR-012 LAR). Kill date 2026-07-15.

### P5.4 — PII memorization probe

Script at `scripts/pii_memorization_probe.py`:

```bash
uv run python scripts/pii_memorization_probe.py \
    --model qwen3-4b-ft-toolcall-q4-latest \
    --pii-list /data/lab/ft/data/known_pii.txt \
    --train-mix /data/lab/ft/data/train_mix.jsonl \
    --max-tokens 64 \
    --out analysis/pii-probe-EXP-013.json
```

Exit 0 = no memorization, exit 1 = at least one hit → file finding.

### P5.5 — n=50 stratified BFCL twin rerun

```bash
uv run python scripts/bfcl_perturbed_twin.py --stratify --n 50 \
    --model qwen3-4b   --out analysis/contamination/bfcl-twin-base-n50.json
uv run python scripts/bfcl_perturbed_twin.py --stratify --n 50 \
    --model qwen3-4b-ft-toolcall-q4-latest \
    --out analysis/contamination/bfcl-twin-ft-n50.json
```

Then update F-019 with the n=50 verdict.

### P5.6 — D5 rebaseline

Pre-reg at `docs/exp/EXP-D5-rebaseline-2026-06.md`. Edit the D5 baseline
sweep YAMLs to use `stratified_per_category(per_category=8, seed=7)`
from `lab.sweep.samplers`. Run the sweeps; record the new floors.

## After the SGLang spike concludes (Phase 8)

Trigger: confirm via the daily log or direct check on
`/data/lab/sglang-spike/` that Phase 0 is done.

### P8.1 — ADR-015 §Phase 0 kill criterion

Add the kill-criterion paragraph to `docs/adr/ADR-015-*.md`. Threshold:
≥2× ollama baseline → accept; <2× → reject.

### P8.2 — Postgres listen_addresses

```bash
# Read /var/lib/pgsql/data/pg_hba.conf first.
sudo $EDITOR /var/lib/pgsql/data/postgresql.conf
# Set: listen_addresses = 'localhost'
sudo systemctl restart postgresql
ss -tln | grep 5432   # expect: 127.0.0.1:5432 + Podman bridge only
```

### P8.3 — LiteLLM compose image pin

```bash
./scripts/pin-compose-digests.sh   # captures non-litellm digests
# Then by hand: pin LiteLLM tag@sha256:... in services/compose.yml
podman compose -f services/compose.yml up -d   # smoke-test
```

### P8.4 — Model-pool digest pinning + sweep YAML rename

- Run `ollama show --modelfile qwen3-4b-ft-toolcall-q4 | grep sha256` per
  promoted model; record digest in `packages/lab-cli/src/lab/models/register.py`.
- Rename `*-latest` litellm aliases in `conf/serving/litellm-config.yaml`
  to versioned aliases (e.g. `qwen3-4b-ft-toolcall-q4-2026-06-13`).
- Update the 10 sweep YAMLs that reference `*-latest`.
- Flip sweep schema `model_pin` from warn-only to fail-mode (audit P3.8
  has the TODO comment marking the line).

### P8.5 — Retire `conf/_archive/*.bak-*` via git tag

```bash
git tag -a llama-swap-pre-2026-06-10 -m "Snapshot before 2026-06-10 changes"
git rm conf/_archive/*.bak-*
git commit -m "chore: drop conf/_archive/*.bak — replaced by tag llama-swap-pre-2026-06-10"
```

### P8.6 — litellm-config api_key dummy cleanup

Replace `api_key: dummy` placeholders with `os.environ/LAB_LITELLM_DUMMY`
references in `conf/serving/litellm-config.yaml`, only if the proxy is
ever exposed beyond `127.0.0.1:4000`.

## Status

**Code-remediation phases P1–P9 are complete and merged to main (2026-07-13).** The
autonomous portion of the audit fix (container egress, trust ceilings, append-only audit
chains, role migration, verify-chain timer, statistical rigor wiring, gate/DAG enforcement,
and the deployable-agent campaign design) is committed. The items below are the ones that
still require **sudo / systemd, irreversible deletes, GPU wall-clock, or an explicit user
decision**.

| Phase | Item | State |
|---|---|---|
| P0/P8 | Bind Ollama / MLflow / Postgres to loopback-only (P0.2.a–c, P8.2) | ⏳ Not yet executed |
| P0 | Bind Ollama to loopback (P0.2.a) | ⏳ `ollama.service` override still sets `OLLAMA_HOST=0.0.0.0:11434` |
| P0 | Bind MLflow to loopback (P0.2.b) | ⏳ Listening on `0.0.0.0:5050` |
| P0/P8 | Postgres `listen_addresses = 'localhost'` (P8.2) | ⏳ Still on tailnet + localhost |
| P7 | HF cache prune (P7.1) | ⏳ Pending user confirmation |
| P7 | FT-out archive + prune (P7.2) | ⏳ Pending user confirmation |
| P7 | Podman overlay inspect/prune (P7.3) | ⏳ Pending user run |
| P7 | Archive abandoned sibling dirs (P7.5) | ⏳ Dry-run only |
| P7 | One-time FT backup (P7.6) | ⏳ Pending destination choice |
| P7 | Install lab-tmpwatch timer (P7.4) | ⏳ Not installed |
| P8 | ADR-015 Phase-0 kill-criterion paragraph (P8.1) | ⏳ Pending SGLang spike conclusion |
| P8 | LiteLLM + model-pool digest pinning, `*-latest` rename, schema fail-mode (P8.3–8.4) | ⏳ Not done |
| P8 | Retire `conf/_archive/*.bak-*` via git tag (P8.5) | ⏳ Not done |
| P8 | litellm-config dummy `api_key` cleanup (P8.6) | ⏳ Not done |
| P5 | GPU re-runs (EXP-013 R1/R2/R3, EXP-016d, EXP-019, PII probe, BFCL twin n=50, D5 rebaseline) | 🧪 GPU-gated / pending |
| P10 | Off-site restic password + age key (REL-4 / N-6) | 👤 User-only |
| Backlog | DATA-5/6 hash hardening, DATA-8 FKs, DATA-9 Ed25519 keyring | ⏳ Backlog |

The live tracker with per-finding detail is at
`/home/user/outputs/claude/lab-audit/REMEDIATION-STATUS.md`.
