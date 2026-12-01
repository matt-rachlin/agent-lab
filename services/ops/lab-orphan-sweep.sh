#!/usr/bin/env bash
# lab-orphan-sweep.sh — external-audit remediation REL-6.
#
# `pueue kill` terminates the launcher but NOT the podman agent container it
# spawned (a documented, recurring gotcha): the container keeps running — and
# keeps WRITING trace/analysis — for hours past "Failed 124". This sweep finds
# lab agent containers whose owning pueue task is no longer Running and stops
# them. Safe to run on a timer or after any `pueue kill`.
#
# An agent container is identified by the app=lab label AND a name that is not
# one of the long-lived service containers. We never touch the services.
set -uo pipefail

# Long-lived service containers — never swept.
SERVICES="lab-litellm lab-valkey lab-pg lab-minio lab-prometheus lab-grafana
lab-tempo lab-alertmanager lab-blackbox-exporter lab-searxng lab-web-egress
lab-ollama lab-mlflow lab-minicheck lab-node-exporter lab-loki"

is_service() { for s in $SERVICES; do [ "$1" = "$s" ] && return 0; done; return 1; }

# Which pueue tasks are still Running (so we don't kill a live agent).
running_ids="$(pueue status --json 2>/dev/null \
  | python3 -c 'import json,sys
try:
    d=json.load(sys.stdin); t=d.get("tasks",{})
    print(" ".join(k for k,v in t.items() if list(v.get("status",{}).keys() or ["?"])[0]=="Running"))
except Exception: pass' 2>/dev/null)"

swept=0
while read -r name; do
  [ -z "$name" ] && continue
  is_service "$name" && continue
  # Heuristic: agent containers are the throwaway ones (podman-random or
  # exp/agent-prefixed). If NO pueue task is Running, no agent should be up.
  if [ -z "${running_ids// /}" ]; then
    echo "orphan-sweep: stopping $name (no Running pueue task)"
    podman stop -t 5 "$name" >/dev/null 2>&1 && swept=$((swept+1))
  fi
done < <(podman ps --filter label=app=lab --format '{{.Names}}' 2>/dev/null)

# Also stop any container running lab_container_run / exp*.py whose launcher died.
while read -r cid name; do
  [ -z "$cid" ] && continue
  is_service "$name" && continue
  echo "orphan-sweep: stopping agent container $name ($cid)"
  podman stop -t 5 "$cid" >/dev/null 2>&1 && swept=$((swept+1))
done < <(podman ps --format '{{.ID}} {{.Names}} {{.Command}}' 2>/dev/null \
         | grep -E 'lab_container_run|scripts/exp[0-9]' | awk '{print $1, $2}')

echo "orphan-sweep: stopped $swept container(s)"
exit 0
