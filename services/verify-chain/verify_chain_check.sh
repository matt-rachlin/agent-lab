#!/usr/bin/env bash
# verify_chain_check.sh — scheduled tamper-evidence check for the two hash chains
# (trust_transitions, agent_action_log). External-audit remediation DATA-2: the
# chains were tamper-EVIDENT but nothing ever ran the check, so a break/fork/tip-
# truncation could sit undetected indefinitely. Run daily via lab-verify-chain.timer.
#
# `lab audit verify` exits 1 ONLY on a post-epoch integrity failure (pre-epoch
# historical damage exits 0). On failure we push an ntfy alert (same channel as
# the sentinel) and also record the tip hash+count as an external attestation so
# tip-truncation (which shortens the chain to a still-valid prefix) is detectable
# across runs.
set -uo pipefail

LAB=/home/user/lab/code
VENV="$LAB/.venv/bin"
ATTEST_DIR=/data/lab/services/verify-chain
ATTEST="$ATTEST_DIR/attestation.log"
mkdir -p "$ATTEST_DIR"

# Load ntfy creds (best-effort; alert is skipped if unset).
[ -f /data/lab/services/alertmanager/adapter.env ] && . /data/lab/services/alertmanager/adapter.env

cd "$LAB" || exit 3
out="$("$VENV/lab" audit verify 2>&1)"
rc=$?

# External attestation: append current tip (hash+count) of each chain so a later
# truncation to a valid shorter prefix is caught by comparing against history.
if command -v psql >/dev/null 2>&1; then
  tip="$(PGPASSWORD="${PG_M_PASSWORD:-}" psql "host=100.64.0.10 port=5432 dbname=lab user=m" -tA -F'|' -c \
    "SELECT 'trust', count(*), coalesce(max(id),0), coalesce((SELECT row_hash FROM trust_transitions ORDER BY id DESC LIMIT 1),'-') FROM trust_transitions
     UNION ALL
     SELECT 'action', count(*), coalesce(max(id),0), coalesce((SELECT row_hash FROM agent_action_log ORDER BY id DESC LIMIT 1),'-') FROM agent_action_log;" 2>/dev/null)"
  ts="$(date -Iseconds 2>/dev/null || true)"
  printf '%s rc=%s\n%s\n' "$ts" "$rc" "$tip" >> "$ATTEST"
fi

if [ "$rc" -ne 0 ]; then
  echo "AUDIT-CHAIN INTEGRITY FAILURE (rc=$rc):" >&2
  echo "$out" >&2
  if [ -n "${NTFY_URL:-}" ] && [ -n "${NTFY_TOPIC:-}" ]; then
    curl -s -m 10 \
      ${NTFY_TOKEN:+-H "Authorization: Bearer $NTFY_TOKEN"} \
      -H "Title: Lab audit-chain integrity FAILURE" \
      -H "Priority: urgent" -H "Tags: rotating_light" \
      -d "verify_chain found a post-epoch break/fork. Run: lab audit verify" \
      "${NTFY_URL%/}/${NTFY_TOPIC}" >/dev/null 2>&1 || true
  fi
  exit 1
fi
exit 0
