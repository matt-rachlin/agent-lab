#!/usr/bin/env bash
# Daily steward production run (EXP-024 / F-047). Queued on the pueue `gpu`
# group by ~/.config/systemd/user/steward.service. Routes the read-only steward
# body THROUGH the container (ADR-039 compliant — the proven EXP-024 path) and
# delivers the morning brief. Failures are intentionally loud (non-zero exit +
# log) so a two-week trial surfaces real production reliability, not silence.
set -uo pipefail

REPO=/data/lab/code
OUT="$REPO/analysis/steward"
STAMP="$(date +%F)"
LOG="$OUT/run-$STAMP.log"
LATEST="$OUT/brief-latest.md"

mkdir -p "$OUT"
cd "$REPO" || { echo "[steward] cannot cd $REPO" >&2; exit 1; }

# labjobs v2 card (ADR-077 §6): scheduled agent-run. Self-registered here
# because steward.service enqueues via raw `pueue add`; fail-soft throughout.
source "$HOME/scripts/labjobs.sh" 2>/dev/null || true
if command -v lj_submit >/dev/null 2>&1; then
  lj_submit --title "steward daily brief" --kind agent-run \
    --descr "Containerized read-only steward body -> morning brief (daily 07:15 timer)." || true
  if [[ -n "${PUEUE_TASK_ID:-}" && -n "${_LJ_JOB_ID:-}" ]]; then
    "$REPO/.venv/bin/labjobs" link "$_LJ_JOB_ID" "pueue_task=$PUEUE_TASK_ID" >/dev/null 2>&1 || true
  fi
  lj_install_default_traps 2>/dev/null || true
fi

{
  echo "[steward] $(date -Is) start (pueue task ${PUEUE_TASK_ID:-?})"
  # Perms self-heal: the container runs as a non-root uid and imports lab code
  # at runtime; an editor/formatter that saved a .py at mode 0640 breaks the
  # import with PermissionError (the recurring chmod-drift gotcha). lab-dispatch
  # does this sweep, but we call lab_container_run directly, so do it here.
  # Cheap + idempotent.
  find "$REPO/packages" "$REPO/scripts" -name '*.py' ! -perm /o=r -exec chmod o+r {} + 2>/dev/null || true
  # Freshness sentinel: remove the stale pointer so we can detect a silent
  # container failure that leaves yesterday's brief in place.
  rm -f "$LATEST"
  .venv/bin/python scripts/lab_container_run.py \
      --spec conf/agents/text-only-litellm-with-lab.yaml \
      --script scripts/steward_daily.py \
      --env-from-file .env
  rc=$?
  echo "[steward] container exit rc=$rc"
} >>"$LOG" 2>&1

if [[ -s "$LATEST" ]]; then
  # Runtime verification gate (audit X-1 / P1): between the container write and
  # delivery, quarantine a brief that leaked chat-scaffold text or is empty
  # (today's brief shipped `thought\n<channel|>` as "OK"). On BLOCK the gate
  # deletes $LATEST + alerts, so the `-s $LATEST` guard below fails and nothing
  # corrupted is delivered. WARN prepends a caveat banner and delivers.
  {
    echo "[steward] running runtime gate"
    .venv/bin/python scripts/steward_gate.py "$LATEST" --stamp "$STAMP"
    echo "[steward] gate rc=$?"
  } >>"$LOG" 2>&1
fi

if [[ -s "$LATEST" ]]; then
  # Deliver: glanceable sticky + an ntfy ping so the user always learns the
  # brief is ready. `sticky` is a shell FUNCTION interactively, so the old
  # `command -v sticky` check failed in the pueue/systemd env and delivery was
  # silently skipped every day (audit P4). Use the CLI's absolute path.
  STICKY_CLI=/home/user/code/experimental/sticky/.venv/bin/sticky-cli
  delivered=""
  if [[ -x "$STICKY_CLI" ]]; then
    "$STICKY_CLI" load "$LATEST" >>"$LOG" 2>&1 && delivered="sticky" \
      || echo "[steward] sticky push failed" >>"$LOG"
  else
    echo "[steward] sticky-cli not found at $STICKY_CLI" >>"$LOG"
  fi
  # ntfy fallback/confirmation (best-effort; verified-to-phone token path).
  if [[ -r /data/lab/services/alertmanager/adapter.env ]]; then
    ( set -a; . /data/lab/services/alertmanager/adapter.env; set +a
      curl -s -o /dev/null --max-time 10 \
        -H "Authorization: Bearer ${NTFY_TOKEN}" -H "Title: steward brief ready" \
        -H "Priority: default" -H "Tags: memo" \
        -d "Morning brief ready ($STAMP): $OUT/brief-$STAMP.md" \
        "${NTFY_URL:-http://127.0.0.1:8090}/${NTFY_TOPIC:-lab-alerts}" ) >>"$LOG" 2>&1 \
      && delivered="${delivered:+$delivered+}ntfy"
  fi
  echo "[steward] $(date -Is) OK — delivered (${delivered:-file-only}) $OUT/brief-$STAMP.md" >>"$LOG"
  printf '{"ts":"%s","brief":"brief-%s.md","channels":"%s"}\n' \
    "$(date -Is)" "$STAMP" "${delivered:-none}" >> "$OUT/delivery.jsonl"
  exit 0
fi

# $LATEST is absent here either because the container produced nothing OR the
# runtime gate quarantined a corrupted brief (the gate already alerted + kept a
# brief-QUARANTINED-*.md). Distinguish the two for the log.
if compgen -G "$OUT/brief-QUARANTINED-$STAMP.md" >/dev/null; then
  echo "[steward] $(date -Is) FAIL — brief QUARANTINED by runtime gate (see $OUT/brief-QUARANTINED-$STAMP.md + gate-ledger.jsonl)" >>"$LOG"
else
  echo "[steward] $(date -Is) FAIL — no brief produced (see container output above)" >>"$LOG"
fi
exit 1
