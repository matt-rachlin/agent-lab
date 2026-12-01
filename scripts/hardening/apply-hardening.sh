#!/usr/bin/env bash
# apply-hardening.sh — plan-lab-hardening-2026-07-15 items 1.7 + 1.9 (LIVE-SAFE).
#
# Applies ONLY the changes that are safe while a GPU eval battery + sweeps are in
# flight — i.e. changes that do NOT restart / recreate / reload any container or
# service beyond a Prometheus config SIGHUP (which does not drop the process):
#
#   (a) merge the blackbox-probes-services alert group into the mounted
#       /data/lab/services/alerts.yml and SIGHUP lab-prometheus to reload it;
#   (b) install the systemd --user OnFailure drop-ins + ntfy-user-notify@.service
#       and `systemctl --user daemon-reload`;
#   (c) PRINT (never apply) the compose-healthchecks.patch instructions — that
#       part recreates containers and is deferred to a GPU-idle window;
#   (d) print the remaining-manual checklist (ntfy route + phone subscribe).
#
# This script NEVER touches compose.yml and NEVER recreates a container. It is
# idempotent: re-running it merges nothing twice and just re-copies drop-ins.
#
# Usage: ./apply-hardening.sh [--force]
#   --force  proceed even if pueue shows Running tasks in the gpu group. Steps a+b
#            are safe during a sweep, so --force is the intended path mid-battery;
#            the guard exists only to make you acknowledge that a sweep is live.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ALERTS_SRC="$HERE/alerts-blackbox.yml"
ALERTS_TARGET="/data/lab/services/alerts.yml"
BLACKBOX_HOME="/data/lab/code/services/blackbox-probes"
ONFAILURE_DIR="$HERE/user-onfailure"
USER_UNIT_DIR="$HOME/.config/systemd/user"
GROUP_MARKER="blackbox-probes-services"

FORCE=0
[[ "${1:-}" == "--force" ]] && FORCE=1

log()  { printf '\033[1;34m[apply]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[fail]\033[0m %s\n' "$*" >&2; exit 1; }

# --- guard: refuse mid-GPU-sweep unless --force -------------------------------
# Reads `pueue status --json` on stdin; exit 0 iff a gpu-group task is Running.
# Handles both pueue schema shapes (tasks as dict-by-id or as list; status as a
# {"Running": {...}} object or a bare string) — see MEMORY note on pueue JSON.
GPU_PROBE_PY='
import json, sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(1)
tasks = data.get("tasks", {})
items = tasks.values() if isinstance(tasks, dict) else tasks
for t in items:
    if t.get("group") != "gpu":
        continue
    st = t.get("status")
    st_key = next(iter(st)) if isinstance(st, dict) else st
    if st_key == "Running":
        sys.exit(0)
sys.exit(1)
'
gpu_running() {
  command -v pueue >/dev/null 2>&1 || return 1
  pueue status --json 2>/dev/null | python3 -c "$GPU_PROBE_PY"
}

if gpu_running; then
  if [[ "$FORCE" -ne 1 ]]; then
    die "pueue has Running task(s) in the gpu group. Steps (a)+(b) are live-safe
      (no container recreate; only a Prometheus SIGHUP reload). Re-run with
      --force to proceed. The compose patch is NOT applied here regardless."
  fi
  warn "gpu group has Running tasks; proceeding under --force (steps a+b are live-safe)."
fi

# --- (a) alerts: merge group + SIGHUP prometheus ------------------------------
log "(a) alert rules"
[[ -f "$ALERTS_SRC" ]] || die "missing $ALERTS_SRC"
[[ -f "$ALERTS_TARGET" ]] || die "missing mounted rule file $ALERTS_TARGET"

# Keep a canonical copy alongside the existing blackbox alerts.yml.
if [[ -d "$BLACKBOX_HOME" ]]; then
  cp -f "$ALERTS_SRC" "$BLACKBOX_HOME/alerts-blackbox.yml"
  log "  staged canonical copy -> $BLACKBOX_HOME/alerts-blackbox.yml"
fi

if grep -q "$GROUP_MARKER" "$ALERTS_TARGET"; then
  log "  group '$GROUP_MARKER' already present in $ALERTS_TARGET — skip merge"
else
  cp -f "$ALERTS_TARGET" "$ALERTS_TARGET.bak-$(date +%Y%m%d-%H%M%S)"
  # Append everything AFTER the `groups:` line of the source (its 2-space-indented
  # group item) onto the existing groups list. Indentation matches the target.
  {
    printf '\n'
    awk 'f{print} /^groups:/{f=1}' "$ALERTS_SRC"
  } >> "$ALERTS_TARGET"
  log "  merged '$GROUP_MARKER' into $ALERTS_TARGET (backup written)"
  # Sanity: the merged file must still parse as YAML.
  python3 -c "import yaml,sys; yaml.safe_load(open('$ALERTS_TARGET'))" \
    || die "merged $ALERTS_TARGET failed YAML parse — restore from the .bak-* copy"
fi

log "  reloading Prometheus (SIGHUP, no restart)"
if podman kill --signal HUP lab-prometheus >/dev/null 2>&1; then
  log "  SIGHUP sent to lab-prometheus"
else
  warn "  could not SIGHUP lab-prometheus (is it running?). Reload manually:
        podman kill --signal HUP lab-prometheus"
fi

# --- (b) systemd --user OnFailure drop-ins ------------------------------------
log "(b) systemd --user OnFailure notifications"
mkdir -p "$USER_UNIT_DIR"
install -m 0644 "$ONFAILURE_DIR/ntfy-user-notify@.service" \
  "$USER_UNIT_DIR/ntfy-user-notify@.service"
log "  installed ntfy-user-notify@.service"

while IFS= read -r conf; do
  rel="${conf#"$ONFAILURE_DIR"/}"          # e.g. lab-backup.service.d/onfailure.conf
  dest="$USER_UNIT_DIR/$rel"
  mkdir -p "$(dirname "$dest")"
  install -m 0644 "$conf" "$dest"
  log "  installed $rel"
done < <(find "$ONFAILURE_DIR" -name onfailure.conf | sort)

systemctl --user daemon-reload
log "  systemctl --user daemon-reload done"

# --- (c) compose patch — PRINT ONLY (deferred) --------------------------------
log "(c) compose healthchecks — DEFERRED (recreates containers; not applied here)"
cat <<EOF
    The healthcheck patch is NOT applied by this script — it requires
    'podman-compose up -d' to recreate lab-pg / lab-mlflow / lab-ollama /
    lab-minicheck / lab-litellm-hostfwd, which is forbidden while sweeps run.
    During a GPU-idle window, from /data/lab/code:

      git apply scripts/hardening/compose-healthchecks.patch
      podman-compose -f services/compose.yml up -d \\
          pg-forward mlflow-forward ollama-forward minicheck-forward litellm-hostfwd

    (Patch header carries the same instructions + the socat healthcheck rationale.)
EOF

# --- (d) remaining-manual checklist -------------------------------------------
log "(d) remaining manual steps"
cat <<'EOF'
    [ ] plan item 0.1 — ntfy routing/subscription for the new alerts:
        - Confirm alertmanager still routes to receiver 'ntfy' (single catch-all
          route; the new alerts inherit severity=critical, no route change needed).
        - Subscribe the phone to topic 'lab-alerts' on the ntfy app (base_url in
          /data/lab/services/ntfy/credentials) so the new probe alerts page you.
        - Optionally fire a test push to confirm end-to-end:
            . /data/lab/services/ntfy/credentials && \
            curl -fsS -H "Authorization: Bearer $token" -d "hardening test" \
                 "http://127.0.0.1:8090/$topic"
    [ ] item 1.8 — apply compose-healthchecks.patch in the next GPU-idle window
        (see step (c)); then verify: podman inspect --format '{{.State.Health.Status}}' lab-pg
EOF

log "done — steps (a) + (b) applied live-safe; (c) deferred; (d) manual."
