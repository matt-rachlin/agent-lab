#!/usr/bin/env bash
# Run _smoke_all.py against every app, using each app's own venv.
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SMOKE="$SCRIPT_DIR/_smoke_all.py"

# (app_dir, scenario_key)
APPS=(
    "expctl:expctl"
    "vram:vram"
    "models:lab_models"
    "traj:traj"
    "runs:lab_runs"
    "docs:lab_docs"
    "today:today"
    "sweep:lab_sweep_tui"
    "proxy:proxy"
    "bench:bench"
    "papers:papers"
    "council:council"
    "labjobs:labjobs"
)

pass=0
fail=0
for entry in "${APPS[@]}"; do
    app="${entry%%:*}"
    key="${entry##*:}"
    venv="$SCRIPT_DIR/$app/.venv/bin/python"
    if [ ! -x "$venv" ]; then
        echo "[$app] SKIP — no venv at $venv"
        echo "[$app]   fix: run 'just apps-sync' (or 'cd apps/$app && uv sync') to create it"
        fail=$((fail+1))
        continue
    fi
    echo "=== $app ==="
    if "$venv" "$SMOKE" "$key"; then
        pass=$((pass+1))
    else
        fail=$((fail+1))
    fi
done

echo ""
echo "summary: $pass passed, $fail failed"
exit $fail
