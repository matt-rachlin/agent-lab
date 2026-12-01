# lab — task runner. `just` to list, `just <recipe>` to run.

set dotenv-load := true
set positional-arguments := true

default:
    @just --list --unsorted

# --- bootstrap / setup ---

# Install pre-commit hooks (pre-commit + pre-push) AND flock-serialize them so
# concurrent sessions sharing this working tree can't race pre-commit's
# intermediate stash. This is the supported install path — do NOT run bare
# `pre-commit install`, which drops the flock wrapper (see scripts/install-git-hooks.sh).
pre-commit-install:
    bash scripts/install-git-hooks.sh

# Repo health doctor. Fails (non-zero) on the gate-actuation gaps the
# 2026-07-10 master review flagged — starting with the uninstalled pre-push
# hook (gitleaks-push + placeholder-SHA gate never fire without it). Run after
# `just bootstrap`; wire into onboarding.
doctor:
    #!/usr/bin/env bash
    set -euo pipefail
    fail=0
    hook="$(git rev-parse --git-path hooks/pre-push)"
    if [ -f "$hook" ]; then
        echo "ok: pre-push hook installed ($hook)"
    else
        echo "FAIL: pre-push hook missing — run 'just pre-commit-install'"
        fail=1
    fi
    # The flock wrapper must be present, else concurrent commits race the
    # pre-commit auto-stash (a bare `pre-commit install` drops it).
    pchook="$(git rev-parse --git-path hooks/pre-commit)"
    if [ -f "$pchook" ] && grep -q 'lab-hook-lock wrapper' "$pchook"; then
        echo "ok: pre-commit hook flock-serialized"
    else
        echo "FAIL: pre-commit hook not flock-wrapped — run 'just pre-commit-install'"
        fail=1
    fi
    # Compose file reachable at the path `services-up` actually uses.
    compose="${LAB_HOME:-/data/lab}/services/compose.yml"
    if [ -f "$compose" ]; then
        echo "ok: compose file reachable ($compose)"
    else
        echo "FAIL: compose file missing at $compose — run 'just _bootstrap-dirs' / check services/ symlink"
        fail=1
    fi
    # Every app that owns a pyproject should have its venv synced.
    missing_venvs=""
    for d in apps/*/; do
        [ -f "$d/pyproject.toml" ] || continue
        [ -x "$d/.venv/bin/python" ] || missing_venvs="$missing_venvs $(basename "$d")"
    done
    if [ -z "$missing_venvs" ]; then
        echo "ok: all app venvs present"
    else
        echo "FAIL: app venv(s) missing:$missing_venvs — run 'just apps-sync'"
        fail=1
    fi
    # uv.lock is fresh w.r.t. the workspace manifests.
    if uv lock --check >/dev/null 2>&1; then
        echo "ok: uv.lock fresh"
    else
        echo "FAIL: uv.lock stale — run 'uv lock'"
        fail=1
    fi
    # litellm→ollama route drift: a route pointing at an absent ollama tag 404s
    # at dispatch and can silently waste a sweep (audit D8/X-8). Warn-only here
    # (ollama may be down when doctor runs); the check exits 0 if it can't list.
    if uv run python scripts/check_litellm_ollama_drift.py; then
        echo "ok: litellm→ollama routes resolve"
    else
        echo "FAIL: litellm route(s) point at absent ollama tags (see above)"
        fail=1
    fi
    if [ "$fail" -ne 0 ]; then
        echo "doctor: $fail check(s) failed"
        exit 1
    fi
    echo "doctor: all checks passed"

# Create the per-environment service-bind directories under $LAB_HOME (or
# the default /data/lab). Idempotent. Called by `bootstrap` so a clean
# checkout becomes runnable without any out-of-band mkdir step (audit P3.2).
_bootstrap-dirs:
    @lab_home="${LAB_HOME:-/data/lab}"; \
    mkdir -p "$lab_home/services/minio-data" \
             "$lab_home/services/prometheus-data" \
             "$lab_home/services/grafana-data" \
             "$lab_home/services/grafana-provisioning" \
             "$lab_home/services/grafana-dashboards" \
             "$lab_home/services/tempo-data" \
             "$lab_home/services/searxng"

# Install all dependencies (creates .venv), wire pre-commit hooks, and
# materialize service-bind dirs. Re-runnable.
bootstrap: pre-commit-install
    uv sync --all-extras
    just _bootstrap-dirs

# Dedicated interpretability venv (.venv-interp): the full workspace PLUS the
# lab-interp `interp` extra (transformer_lens + torch). Kept SEPARATE from
# .venv so the mypy/pyright gate (which runs via `uv run` against .venv) never
# sees transformer_lens or the transformers pin it drags in. Run interp
# scripts with `.venv-interp/bin/python scripts/expNNN_*.py`. Re-runnable.
interp-setup:
    UV_PROJECT_ENVIRONMENT=.venv-interp uv sync --all-packages --all-extras
    @echo "interp venv ready: run scripts with .venv-interp/bin/python"

# Create the Postgres `lab` database
db-create:
    createdb lab || echo "lab DB already exists"

# Apply all SQL migrations
db-migrate:
    @for f in packages/lab-core/src/lab/migrations/*.sql; do echo "applying $f"; psql -d lab -f "$f"; done

# Full DB init: create + migrate
db-init: db-create db-migrate

# Drop and recreate the DB (DANGEROUS)
db-reset:
    dropdb lab && createdb lab && just db-migrate

# --- services (Podman containers) ---

# Preflight check on required env vars (warn-only; never blocks)
env-doctor:
    -uv run lab env doctor

# Bring up MinIO + MLflow + LiteLLM proxy.
#
# compose.yml is tracked at services/compose.yml (repo source of truth) and
# symlinked from $LAB_HOME/services/compose.yml. We invoke it via the
# $LAB_HOME path so the compose file's *relative* references (`.env`,
# `./grafana-admin-password`, ./web-egress/, ./searxng) resolve against
# $LAB_HOME/services/ where those secrets/configs live — running it from the
# repo dir would look for them under the repo (2026-07-10 review, DevEx #1 /
# Deps #2).
services-up:
    -uv run lab env doctor || echo "(env doctor warned — continuing)"
    podman-compose -f "${LAB_HOME:-/data/lab}/services/compose.yml" up -d

services-down:
    podman-compose -f "${LAB_HOME:-/data/lab}/services/compose.yml" down

services-logs:
    podman-compose -f "${LAB_HOME:-/data/lab}/services/compose.yml" logs -f

services-status:
    podman ps --filter "label=app=lab"

# --- agent sandbox (Phase 6b) ---

# Build the per-cell agent sandbox image (Fedora minimal + python3.13 + uv +
# ripgrep, runs as uid 10001 in /workspace). Writes the image digest to
# conf/sandbox-image.sha so experiment_runs can record the hash it executed
# against.
sandbox-build:
    uv run lab agent sandbox build

# Smoke-test the sandbox under gVisor; prints "ok" or fails loudly.
sandbox-smoke:
    podman run --rm --runtime=runsc --security-opt label=disable --runtime-flag=ignore-cgroups \
        --network=none lab-agent-sandbox:0.1 python3 -c 'print("ok")'

# --- rerank server (Phase 7.1) ---

# Install + enable the host-side rerank server as a systemd user unit.
# Copies services/rerank.service to ~/.config/systemd/user/ so
# `systemctl --user` can manage it; then daemon-reload + enable + start.
rerank-install:
    install -D -m 0644 services/rerank.service \
        ~/.config/systemd/user/rerank.service
    systemctl --user daemon-reload
    systemctl --user enable --now rerank.service
    @echo "rerank.service installed; healthz:"
    @sleep 1 && curl -sS http://127.0.0.1:8401/healthz || \
        echo "(not yet responsive — check 'just rerank-status')"

# Stop + disable + remove the systemd unit (leaves the source in repo).
rerank-uninstall:
    -systemctl --user disable --now rerank.service
    -rm -f ~/.config/systemd/user/rerank.service
    systemctl --user daemon-reload

# Show service status + recent journal.
rerank-status:
    @systemctl --user status rerank.service --no-pager || true
    @echo "--- last 20 log lines ---"
    @journalctl --user -u rerank.service -n 20 --no-pager || true

# Restart after a code change (no need to reinstall unless service file changed).
rerank-restart:
    systemctl --user restart rerank.service
    @sleep 1 && curl -sS http://127.0.0.1:8401/healthz

# --- daily-log timer (G6) ---

# Enable the daily-log auto-roll timer (runs at 23:50, commits non-empty daily log).
# Unit files live in ~/.config/systemd/user/ (written by DevOps wiring).
# Run once to install; the timer persists across reboots.
install-daily-log-timer:
    systemctl --user daemon-reload
    systemctl --user enable --now lab-daily-log-roll.timer
    @echo "lab-daily-log-roll.timer enabled"
    @systemctl --user status lab-daily-log-roll.timer --no-pager || true

# Install the lab-tmpwatch timer (prunes /data/lab/tmp/ files older than 7 days,
# keeping canary-*.yaml). Added by 2026-06-15 audit P7.4.
install-tmpwatch-timer:
    install -D -m 0644 services/lab-tmpwatch.service ~/.config/systemd/user/lab-tmpwatch.service
    install -D -m 0644 services/lab-tmpwatch.timer   ~/.config/systemd/user/lab-tmpwatch.timer
    systemctl --user daemon-reload
    systemctl --user enable --now lab-tmpwatch.timer
    @echo "lab-tmpwatch.timer enabled"
    @systemctl --user list-timers lab-tmpwatch.timer --no-pager

# Install the README counter post-commit hook (self-heals counter staleness
# after each commit). Local to this clone — not versioned. Idempotent.
install-post-commit-hook:
    bash scripts/install-post-commit-hook.sh

# --- backup ---

# Nightly off-array snapshot to /mnt/backup/lab: 3 PG dumps + MinIO lab/mlflow mirrors +
# ft/out + kbs indexes + awq + analysis (rsync, hardlink-deduped) + git bundle; tiered
# retention (daily-14, weekly-8).
backup:
    bash scripts/backup.sh

# What's in the backup tree?
backup-status:
    @echo "=== latest 5 daily snapshots ==="
    @ls -lat /mnt/backup/lab/daily/ 2>/dev/null | head -6
    @echo "=== total backup size ==="
    @du -sh /mnt/backup/lab 2>/dev/null || echo "(no backups yet)"

# --- model management ---

# Pull a curated initial set of local Ollama models
models-pull:
    @for m in qwen3:14b-q4_K_M qwen3:8b llama3.1:8b-instruct-q4_K_M phi4:latest gemma3:12b-it-q4_K_M gemma4:12b; do \
        echo "pulling $m"; ollama pull "$m" || true; \
    done

# Register pulled models (local + cloud) into the lab.models table
models-register:
    uv run python -m lab.models.register

# --- sanity tests ---

# Test that we can write a manifest and store it
manifest-test:
    uv run python -m lab.manifest --test

# Test the Valkey-backed GPU lease
gpu-lease-test:
    uv run python -m lab.gpu_lease --test

# Test Ollama Cloud auth
cloud-test:
    uv run python -m lab.models.cloud_test

# --- quality gates ---

# Ruff check over the wide scope (packages/scripts/tests + apps/benchmarks/tools),
# kept identical to CI's `ruff check` step so `just lint` and CI can't disagree.
lint:
    uv run ruff check packages/ scripts/ tests/ apps/ benchmarks/ tools/

fmt:
    uv run ruff format packages/ scripts/ tests/ apps/ benchmarks/ tools/

# Same scope as `lint` / CI so the format gate can't drift from the lint gate.
fmt-check:
    uv run ruff format --check packages/ scripts/ tests/ apps/ benchmarks/ tools/

types:
    uv run mypy packages

# Phase 13.8: 2nd-opinion type checker. Catches a handful of
# argument/overload issues mypy's plugins suppress; config in
# pyproject.toml [tool.pyright].
pyright:
    uv run pyright packages

# Unit suite. `-n auto` (pytest-xdist) fans the ~2.9k tests across CPU cores,
# cutting the ~98s serial tail to ~20-30s so the gate actually gets run.
# `--dist=loadgroup` keeps subprocess-heavy tests (e.g. preflight overlap) that
# load large FT corpora serialized on one worker, avoiding SIGSEGV/OOM races.
# LAB_OFFLINE_TESTS arms the pytest-socket network kill-switch (see conftest.py)
# so unit-suite offline-ness is a checked property, not an accident of mocking.
# KNOWN GAP (2026-07-15) — packages/*/tests run in NO gate, and closing it
# needs a test database, not a path edit. testpaths=["tests"] excludes the
# per-package suites (lab-crew 46, lab-platform/labjobs 45, lab-heddle) —
# including every test pinning ADR-069's liveness amendment and the guard that
# the crew hook cannot write the live roster. Both ways in are blocked today:
#   * WITH LAB_OFFLINE_TESTS: pytest-socket blocks the PG the store suite exists
#     to exercise (errors), and one lab-heddle test fails independently.
#   * WITHOUT it: the store suite writes the REAL `lab` DB and leaves rows —
#     47 stray labjob cards per run. Gating that would pollute production on
#     every `just check`, which is the exact bug c94e433b just fixed.
# The fix is an isolated test DB (or transactional rollback) for the PG-touching
# suites; then wire them in here. Run by hand meanwhile (and clean up after):
#   uv run pytest packages/lab-crew/tests packages/lab-platform/tests -q
test:
    LAB_OFFLINE_TESTS=1 uv run pytest tests/unit -q -n auto --dist=loadgroup

# Serial fallback for debugging xdist-hostile failures (shared fixtures, order
# effects) — same offline enforcement, one worker.
test-serial:
    LAB_OFFLINE_TESTS=1 uv run pytest tests/unit -q

test-integration:
    uv run pytest tests/integration -q -m integration

# Coverage over the unit suite. Prints the per-module + total report
# (config in pyproject.toml [tool.coverage.*]). CI enforces a floor via
# --cov-fail-under; this recipe is the local, no-floor measurement.
cov:
    LAB_OFFLINE_TESTS=1 uv run pytest tests/unit --cov --cov-report=term-missing -q -n auto

# Phase 13.8 follow-up: the 5 real errors pyright surfaced (mypy plugins
# missed them) have been fixed, so pyright is now part of `check` as a
# 2nd-opinion gate alongside mypy.
check: lint fmt-check types pyright test
    @echo "--- audit: HF revision pins (ratchet, P3.5 / audit X-6)"
    # Enforcing ratchet: 25 grandfathered hits (mostly local-json `load_dataset`
    # + local-path model dirs the scanner can't distinguish from remote HF loads,
    # plus a few real from_pretrained sites tracked for backfill). Fails on any
    # NEW unpinned load. Lower the bound as real sites get pinned; never raise it.
    uv run python scripts/audit_dataset_revisions.py --allow-hits 23
    @echo "all clean"

# --- session-start hygiene (G5) ---

# Print a 1-line-per-bucket summary of repo hygiene. Run at session start.
dirty:
    #!/usr/bin/env bash
    set -euo pipefail
    BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "HEAD")
    STRATEGIC_MD=$(git ls-files --others --exclude-standard \
        docs/adr/ docs/exp/ docs/findings/ docs/log/ docs/writeups/ docs/protocols/ \
        2>/dev/null | { grep '\.md$' || true; } | wc -l | tr -d ' ')
    SWEEP_YAML=$(git ls-files --others --exclude-standard conf/sweep/ \
        2>/dev/null | { grep '\.yaml$' || true; } | wc -l | tr -d ' ')
    IN_TREE_BAKS=$(git ls-files packages/ scripts/ conf/ tools/ tests/ \
        2>/dev/null | { grep '\.bak' || true; } | wc -l | tr -d ' ')
    if git ls-files --others --exclude-standard 2>/dev/null \
            | grep -qE '(^\.env\.bak|unsloth_compiled_cache/)'; then
        SHOULD_IGNORE=yes
    else
        SHOULD_IGNORE=no
    fi
    MODIFIED=$(git status --porcelain 2>/dev/null | { grep -E '^[^?]' || true; } | wc -l | tr -d ' ')
    AHEAD=0
    if git rev-parse --abbrev-ref --symbolic-full-name "@{u}" >/dev/null 2>&1; then
        AHEAD=$(git rev-list --count "@{u}..HEAD" 2>/dev/null || echo 0)
    fi
    echo "strategic docs uncommitted (docs/{adr,exp,findings,log,writeups,protocols}/*.md): $STRATEGIC_MD"
    echo "sweep configs uncommitted (conf/sweep/*.yaml): $SWEEP_YAML"
    echo "in-tree backups (banned, must be removed): $IN_TREE_BAKS"
    echo "should-be-ignored present (.env.bak*, unsloth_compiled_cache/): $SHOULD_IGNORE"
    echo "modified tracked files: $MODIFIED"
    echo "branch ahead of origin/$BRANCH: $AHEAD commits"

# List actual paths for each non-zero dirty bucket.
dirty-detail:
    #!/usr/bin/env bash
    set -euo pipefail
    echo "=== untracked strategic .md ==="
    git ls-files --others --exclude-standard \
        docs/adr/ docs/exp/ docs/findings/ docs/log/ docs/writeups/ docs/protocols/ \
        2>/dev/null | { grep '\.md$' || true; } || echo "  (none)"
    echo "=== untracked sweep .yaml ==="
    git ls-files --others --exclude-standard conf/sweep/ \
        2>/dev/null | { grep '\.yaml$' || true; } || echo "  (none)"
    echo "=== in-tree .bak* (packages/scripts/conf/tools/tests) ==="
    git ls-files packages/ scripts/ conf/ tools/ tests/ \
        2>/dev/null | { grep '\.bak' || true; } || echo "  (none)"
    echo "=== should-be-ignored present ==="
    git ls-files --others --exclude-standard \
        2>/dev/null | { grep -E '(^\.env\.bak|unsloth_compiled_cache/)' || true; } || echo "  (none)"
    echo "=== modified tracked files ==="
    git status --porcelain 2>/dev/null | { grep -E '^[^?]' || true; } || echo "  (none)"

# --- benchmarks (Phase 13.3) ---

# Run every bench under benchmarks/, append to history.csv, print
# the regression summary, and write benchmarks/latest.md.
bench:
    uv run python -m benchmarks.runner

# Quick subset — only the benches that need no GPU lease / no Ollama.
bench-quick:
    uv run python -m benchmarks.runner --quick

# --- docs ---

docs-serve:
    uv run --extra docs mkdocs serve

docs-build:
    uv run --extra docs mkdocs build

# --- experiment ergonomics ---

today:
    @date_str=$(date +%Y-%m-%d); \
    f="docs/log/$date_str.md"; \
    if [ ! -f "$f" ]; then \
        echo "# $date_str\n\n## Intent today\n\n## Did\n\n## Stuck on / questions\n\n## Notes\n\n## Tomorrow\n" > "$f"; \
        echo "created $f"; \
    fi; \
    ${EDITOR:-vi} "$f"

# Scaffold a new experiment plan: just exp 042 "qwen quant sweep"
exp NUM TITLE:
    @slug=$(echo "{{TITLE}}" | tr ' ' '-' | tr '[:upper:]' '[:lower:]'); \
    f="docs/exp/EXP-{{NUM}}-$slug.md"; \
    cp docs/_templates/experiment.md "$f"; \
    echo "created $f"

# Scaffold a new ADR
adr NUM TITLE:
    @slug=$(echo "{{TITLE}}" | tr ' ' '-' | tr '[:upper:]' '[:lower:]'); \
    f="docs/adr/ADR-{{NUM}}-$slug.md"; \
    cp docs/_templates/adr.md "$f"; \
    echo "created $f"

# --- KB versioning (post-DVC-removal — ADR-024, 2026-06-15 audit P3.7) ---
#
# DVC was removed by ADR-024. KBs are now tracked directly in MinIO via
# `scripts/migrate-kbs-bash-to-minio.sh` + per-corpus `manifest.json` files.
# These recipes call the migration script and `mc` (MinIO Client) directly.

# Publish current KB state to MinIO. The KB data must live at
# kbs/<KB>/{index,chunks}/. Uploads via `mc cp` and rewrites manifest.json.
kb-publish KB:
    scripts/migrate-kbs-bash-to-minio.sh {{KB}}

# Pull a KB from MinIO into kbs/<KB>/. Reads kbs/<KB>/manifest.json
# (sha256 + S3 URL per file) and mirrors back to the local tree.
kb-pull KB:
    @if [ ! -f kbs/{{KB}}/manifest.json ]; then \
        echo "no manifest for KB '{{KB}}' — run 'just kb-publish {{KB}}' first"; exit 1; \
    fi
    mc cp --recursive lab/lab-corpora/{{KB}}/ kbs/{{KB}}/

# List KBs tracked by a manifest.
kb-list:
    @ls kbs/*/manifest.json 2>/dev/null | sed 's|kbs/||;s|/manifest.json||' || echo "no KBs tracked"

# Show status (compares on-disk sha256 against manifest.json).
kb-status:
    @for kb in $(just kb-list); do \
        echo "--- $kb"; \
        if [ -f "kbs/$kb/manifest.json" ]; then \
            uv run python -c "import json,hashlib,pathlib; m=json.loads(pathlib.Path(f'kbs/$kb/manifest.json').read_text()); [print(f'{e[\"path\"]}: {\"OK\" if hashlib.sha256(pathlib.Path(f\"kbs/$kb/{e[\"path\"]}\").read_bytes()).hexdigest()==e[\"sha256\"] else \"DRIFT\"}' if pathlib.Path(f'kbs/$kb/{e[\"path\"]}').exists() else f'{e[\"path\"]}: MISSING') for e in m['files']]"; \
        fi; \
    done

# --- eval dashboard (Phase 15.3) ---

# Launch the local Streamlit eval dashboard at http://localhost:8501.
# Requires the dash extra: `uv sync -E dash` (or `uv sync --all-extras`).
dash:
    uv run streamlit run apps/eval-dashboard/Home.py

# --- papers cache (Phase 16.5) ---

# Add a paper to the local cache by arXiv id, DOI, or URL.
papers-add ID:
    uv run python tools/add_paper.py {{ID}}

# Same as papers-add but writes a stub PDF instead of fetching the real one
# (useful when offline or sandboxed).
papers-add-stub ID:
    uv run python tools/add_paper.py {{ID}} --stub

# List all cached papers.
papers-list:
    @ls ~/research/papers/ 2>/dev/null | grep -v README || echo "(no papers cached)"

# --- DuckDB analytics cache (Phase 16.6) ---

# Refresh the local DuckDB analytics cache at ~/.cache/lab/analytics.duckdb.
# Mirrors experiments / experiment_runs / eval_results / agent_logs / findings
# / models / tasks from Postgres for sub-second ad-hoc queries.
analyze-refresh:
    uv run python -m tools.refresh_analytics_cache

# Force-refresh the analytics cache regardless of staleness.
analyze-refresh-force:
    uv run python -m tools.refresh_analytics_cache --force

# --- dependency hygiene (2026-07-10 review, Deps batch) ---

# Vulnerability audit of the resolved lock (uv.lock). Prefers osv-scanner
# (native uv.lock reader); falls back to pip-audit over `uv export --frozen`
# with --no-deps so the pydantic override's ResolutionImpossible never fires.
# Warn-only — reports advisories, never gates. Also wired as a weekly timer
# (scripts/systemd/lab-dep-audit.{service,timer}).
dep-audit:
    uv run python scripts/dep_audit.py

# Regenerate the container pip-install pin blocks from uv.lock (writes the
# Containerfiles in place). Run after `uv lock`.
container-pins:
    uv run python scripts/gen_container_pins.py --write

# Fail if any Containerfile pin block has drifted from uv.lock (CI drift gate).
container-pins-check:
    uv run python scripts/gen_container_pins.py --check

# Install the weekly dependency-audit systemd user timer (warn-only).
install-dep-audit-timer:
    install -D -m 0644 scripts/systemd/lab-dep-audit.service ~/.config/systemd/user/lab-dep-audit.service
    install -D -m 0644 scripts/systemd/lab-dep-audit.timer   ~/.config/systemd/user/lab-dep-audit.timer
    systemctl --user daemon-reload
    systemctl --user enable --now lab-dep-audit.timer
    @echo "lab-dep-audit.timer enabled"
    @systemctl --user list-timers lab-dep-audit.timer --no-pager

# ---------------------------------------------------------------------------
# apps — per-app venv lifecycle (each TUI owns its own venv; see apps/README.md)
# ---------------------------------------------------------------------------

# Sync every app's own venv (`uv sync` in each app dir that owns a pyproject).
# eval-dashboard has no pyproject (rides the root `dash` extra) and is skipped.
apps-sync:
    #!/usr/bin/env bash
    set -euo pipefail
    for d in apps/*/; do
        app="$(basename "$d")"
        [ -f "$d/pyproject.toml" ] || continue
        echo "=== uv sync $app ==="
        (cd "$d" && uv sync)
    done

# Run the cross-app import/smoke harness against every app's own venv.
# Reports a clear per-app SKIP (with the fix) when a venv is missing.
apps-smoke:
    ./apps/_smoke_all.sh

# Run each app's pytest suite in its own venv, where tests exist. Apps without
# their own venv but riding the root extra (eval-dashboard) run under `uv run`.
apps-test:
    #!/usr/bin/env bash
    set -uo pipefail
    fail=0
    for d in apps/*/; do
        app="$(basename "$d")"
        [ -d "$d/tests" ] || continue
        if ! find "$d/tests" -name 'test_*.py' -print -quit | grep -q .; then
            echo "[$app] tests/ present but no test_*.py — skipping"
            continue
        fi
        if [ -x "$d/.venv/bin/python" ]; then
            echo "=== pytest $app (own venv) ==="
            (cd "$d" && .venv/bin/python -m pytest tests -q) || fail=$((fail+1))
        elif [ ! -f "$d/pyproject.toml" ]; then
            echo "=== pytest $app (root venv — rides root extra) ==="
            uv run python -m pytest "$d/tests" -q || fail=$((fail+1))
        else
            echo "[$app] no venv — run 'just apps-sync' (skipping tests)"
            fail=$((fail+1))
        fi
    done
    echo ""
    echo "apps-test: $fail app(s) failed/blocked"
    exit $fail
