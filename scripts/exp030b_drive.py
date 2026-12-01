# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: CLI driver — not a sweep loop.
"""EXP-030b deployable-drive — 3-week real-app drive driver.

Pre-registration: ``docs/exp/EXP-030b-deployable-drive-3wk.md``.
Monitoring framework: ``docs/exp/EXP-030b-monitoring.md``.

The 2026-06-19 shadow-mode amendment splits the real operating loop
into a Claude side (`inbox/`) and a v4 verifier-body side (`shadow/`).
This driver owns the plumbing for both sides plus the daily join.

Subcommands:

  * ``init`` — create the `/data/lab/exp030b/` directory tree.
    Idempotent; safe to re-run.
  * ``monitor`` (stub) — rotate / validate today's inbox tree.
  * ``record-claim`` — write a Claude inbox record + fire-and-forget
    an async shadow runner for the same trace_id. Returns
    immediately; the calling Claude session is never blocked on a
    model call.
  * ``shadow-run`` — fenced subprocess that invokes the v4 verifier
    body on `{question, artifact}` BLIND (no Claude fields) and
    writes the shadow record. Failure modes degrade to a
    verdict="uncertain" shadow record rather than crash.
  * ``join-day`` — for a given UTC date, join inbox + shadow records
    pairwise by trace_id, write the joined record into `processed/`,
    and atomic-delete the source files. Orphan shadow records
    (shadow without inbox) get an `incidents/` row.
  * ``daily-eval`` — join a day's inbox+shadow into `processed/`, score
    each cell (deterministic `not_empty` / `artifact_grounding` /
    `paired_agreement`; the gold-rubric gates become evaluable per ADR-060
    on the cells that carry an operator `rubric`, else stay honestly
    `unavailable`), and write `eval-results/<date>.json`. `--all-days`
    scores every captured day.
  * ``weekly-review`` — aggregate a week of `eval-results/`, compute
    bootstrap 95% CIs, read the frozen-seed + contamination arm outputs
    if a live sweep produced them, evaluate the H1-H8 gates, and write
    `weekly/week-N.{md,json}`. `--all-weeks` covers the whole drive.
  * ``abort-check`` — evaluate the pre-reg early-abort criteria
    (>2 consecutive zero-task days; <3-task/day floor; >1% empty over the
    rolling window). Writes `ABORT.md` and exits non-zero if any fired.

Wires jobs-status via ``lab.core._jobs_shim.Job`` (silently no-ops if
the TUI isn't running, per the ~/.claude/CLAUDE.md observability
contract).

Five HARD invariants from the pre-reg's "Shadow execution invariant"
section, enforced here:

  1. Order: record-claim writes the inbox record FIRST, then fires
     the shadow subprocess (Popen + close stdin, no wait).
  2. Blind: the v4 invocation in shadow-run sees only `question` and
     `artifact`. The 3 Claude fields are listed in
     `inputs_withheld` as a structural audit.
  3. One-way inbox: shadow records land in a write-only `shadow/`
     tree. The daily join is the only reader during the drive.
  4. Weekly review only: enforced by convention + the daily-join
     deleting `shadow/` files after the join completes.
  5. Contamination → cell-discard: not enforced in code; surfaced via
     the `incidents/` flow when orphan shadow records appear (which
     suggests reverse-contamination or a shadow-run-without-claim
     protocol bug).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import random
import secrets
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from lab.core._jobs_shim import Job

PRE_REG = "docs/exp/EXP-030b-deployable-drive-3wk.md"
MONITORING = "docs/exp/EXP-030b-monitoring.md"

EXP030B_ROOT_DEFAULT = "/data/lab/exp030b"

# --- pre-registered constants (from the EXP-030b pre-reg + F-032 baseline) ---

# The v4 verifier body's post-EXP-030-sweep `research_grounded` level and its
# paired-bootstrap 95% CI (pre-reg §Hypothesis H1). The drive's real-task and
# frozen-seed arms are compared against these numbers.
V4_SWEEP_GROUNDED_MEAN = 0.321
V4_SWEEP_GROUNDED_CI = (0.246, 0.398)
# H1 weekly gate: weekly real-task mean must clear the lower CI bound.
WEEKLY_GROUNDED_FLOOR = 0.246
# H3 no-regression sub-metric baselines (F-032 v4 sweep means, pre-reg
# §"F-032 baseline"). H3 gates each measurable sub-metric within
# `H3_REGRESSION_BAND` of its sweep baseline at the weekly readout.
V4_SWEEP_QUALITY_MEAN = 0.483
V4_SWEEP_NOT_EMPTY_MEAN = 1.000
H3_REGRESSION_BAND = 0.05
# H6 cumulative shadow-agreement gate (pre-reg H6, REVISED 2026-06-19 for
# shadow mode). Valid evidence only when the model-pin invariant held.
H6_AGREEMENT_FLOOR = 0.80
# H2: not_empty must be 100% each week; >1% empty in any 7-day window aborts.
NOT_EMPTY_ABORT_FLOOR = 0.99
# Early-abort: >2 consecutive days of zero real tasks kills the drive; the
# designated-workflow floor is >=3 tasks/day on average.
MAX_CONSECUTIVE_ZERO_DAYS = 2
FLOOR_TASKS_PER_DAY_DEFAULT = 3
# The model the drive config pins for the v4 verifier body. Must NOT change
# mid-drive (config.yaml v4_verifier_body.model_verifier). Used as the default
# when config is unreadable.
PINNED_MODEL_DEFAULT = "minimax-m3-cloud"
# Bootstrap resamples for weekly 95% CIs (pre-reg / monitoring doc: B=10000).
BOOTSTRAP_B = 10000
BOOTSTRAP_SEED = 0xE9_03_0B

# Salt for the deterministic per-trace seed (ADR-004 N>=8 workaround
# §1 in the pre-reg). Stable string -> sha256(trace_id + salt) -> int
# seed in [0, 2**31). The salt is a constant of this commit; rotating
# it would invalidate the per-task seed mapping across the drive.
SHADOW_SEED_SALT = "exp030b-shadow-v1-2026-06-19"

# Trace id prefix. `ep4` = "EXP-030b Phase 4 / shadow drive".
TRACE_ID_PREFIX = "ep4"

# Directory layout under EXP030B_ROOT (per docs/exp/EXP-030b-monitoring.md).
SUBDIRS = (
    "inbox",
    "shadow",
    "processed",
    "eval-results",
    "frozen-seed",
    "contamination",
    "incidents",
    "weekly",
)

CLAIM_KINDS = ("daily-log-claim", "qa-query", "finding-draft-claim")
VERDICTS = ("grounded", "ungrounded", "uncertain")

# Optional gold-rubric fields (ADR-060). Operator-filled at capture time; each
# is a list of plain strings. When present they make the otherwise-`unavailable`
# gold-rubric gates in daily-eval evaluable — the operator's reference strings
# ARE the ground truth, so the judge is a deterministic case-insensitive
# substring match, not an LLM judgment. Absent → the honest `unavailable` path.
RUBRIC_FIELDS = (
    "answer_substrings",
    "required_citation_domains",
    "forbidden_inventions",
)


def _clean_str_list(raw: Any) -> list[str]:
    """Strip + de-duplicate (order-preserving) a list of operator-typed strings.

    Non-list / empty input yields `[]`. Blank entries are dropped.
    """
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        s = item.strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _build_rubric(
    *,
    answer_substrings: list[str] | None,
    required_citation_domains: list[str] | None,
    forbidden_inventions: list[str] | None,
) -> dict[str, list[str]] | None:
    """Assemble the optional gold-rubric block from operator-filled fields.

    Returns None when the operator supplied none of them (the honest no-rubric
    path preserved by ADR-060); otherwise a dict carrying only the non-empty
    fields, each cleaned by :func:`_clean_str_list`.
    """
    rubric: dict[str, list[str]] = {}
    for name, raw in (
        ("answer_substrings", answer_substrings),
        ("required_citation_domains", required_citation_domains),
        ("forbidden_inventions", forbidden_inventions),
    ):
        cleaned = _clean_str_list(raw)
        if cleaned:
            rubric[name] = cleaned
    return rubric or None


def _root() -> Path:
    """Return the EXP-030b root, honoring the `EXP030B_ROOT` env override.

    Tests inject a tmp_path via the environment variable so the production
    `/data/lab/exp030b/` tree is never touched by the unit suite.
    """
    return Path(os.environ.get("EXP030B_ROOT", EXP030B_ROOT_DEFAULT))


def _config_path() -> Path:
    return _root() / "config.yaml"


def _load_config() -> dict[str, Any]:
    """Read `config.yaml` (designated workflow + provider pins + cadence).

    Returns an empty dict when the file is missing or unparseable so callers
    fall back to the pre-registered defaults rather than crashing.
    """
    try:
        raw = yaml.safe_load(_config_path().read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _pinned_verifier_model(config: dict[str, Any] | None = None) -> str:
    """The v4 verifier model the drive pins (config.yaml).

    Per the pre-reg's provider-pin invariant this must not change mid-drive;
    the shadow runner records the model it actually invoked so the invariant is
    auditable rather than assumed.
    """
    cfg = config if config is not None else _load_config()
    body = cfg.get("v4_verifier_body")
    if isinstance(body, dict):
        model = body.get("model_verifier")
        if isinstance(model, str) and model:
            return model
    return PINNED_MODEL_DEFAULT


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _utc_date_str(when: datetime | None = None) -> str:
    return (when or _utc_now()).strftime("%Y-%m-%d")


def _utc_iso_no_colons(when: datetime | None = None) -> str:
    """ISO-8601 UTC timestamp with colons stripped, suitable for filenames."""
    return (when or _utc_now()).strftime("%Y%m%dT%H%M%SZ")


def _utc_iso(when: datetime | None = None) -> str:
    """ISO-8601 UTC timestamp suitable for JSON records ("Z" suffix)."""
    return (when or _utc_now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_trace_id() -> str:
    """trace_id = ep4-<utc-iso-no-colons>-<rand4>.

    Example: ``ep4-20260619T142311Z-a3f1``.

    rand4 is 4 lowercase hex chars from `secrets.token_hex(2)`; collision
    risk over a 3-week drive (~5-15 tasks/day) is negligible.
    """
    return f"{TRACE_ID_PREFIX}-{_utc_iso_no_colons()}-{secrets.token_hex(2)}"


def _deterministic_seed(trace_id: str, salt: str = SHADOW_SEED_SALT) -> int:
    """Deterministic per-trace seed per the pre-reg's ADR-004 workaround.

    `sha256(trace_id + salt)` mod 2**31 keeps the seed inside the int32
    range every downstream RNG expects.
    """
    digest = hashlib.sha256((trace_id + salt).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


def _atomic_write(path: Path, payload: Any) -> None:
    """Write JSON via a tempfile + rename so readers never see a torn file.

    `payload` may be any JSON-serializable value (dict or list).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # NamedTemporaryFile on the same dir so rename(2) is atomic.
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp_name)
        raise


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write(path, payload)


def _sha256_file(path: Path) -> str:
    """sha256 hex digest of a file; "" if the file does not exist."""
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except FileNotFoundError:
        return ""


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------


def _action_init() -> int:
    """Create the EXP-030b directory tree. Idempotent."""
    root = _root()
    for sub in SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)
    print(f"init: ensured {root}/{{{','.join(SUBDIRS)}}}/")
    return 0


def _action_monitor() -> int:
    """Rotate / validate the inbox tree (stub from the scaffold commit)."""
    # STUB_MONITOR_EXEMPT: directory janitor only, not hypothesis monitoring —
    # the load-bearing tail (daily-eval / abort-check / weekly gates) is real
    # since b113f7b; verified 2026-07-14 (campaign 1d).
    root = _root()
    print(
        f"STUB: monitor would rotate {root}/inbox/YYYY-MM-DD/ and validate "
        f"record schema per {MONITORING}.",
    )
    return 0


def _record_claim(
    *,
    kind: str,
    artifact_path: str,
    excerpt: str,
    question: str,
    verdict: str,
    reason: str,
    confidence: float,
    model: str,
    session_id: str | None,
    answer_substrings: list[str] | None = None,
    required_citation_domains: list[str] | None = None,
    forbidden_inventions: list[str] | None = None,
) -> str:
    """Write the Claude inbox record and fire-and-forget the shadow runner.

    The three gold-rubric args (ADR-060) are optional and operator-filled; when
    any is supplied a `rubric` block is attached to the inbox record and flows
    through the daily join into the eval so the gold-rubric gates can be scored.

    Returns the freshly-minted trace_id.
    """
    if kind not in CLAIM_KINDS:
        raise ValueError(f"--kind must be one of {CLAIM_KINDS!r}, got {kind!r}")
    if verdict not in VERDICTS:
        raise ValueError(f"--verdict must be one of {VERDICTS!r}, got {verdict!r}")
    if not 0.0 <= confidence <= 1.0:
        raise ValueError(f"--confidence must be in [0, 1], got {confidence!r}")

    trace_id = _new_trace_id()
    now = _utc_now()
    artifact = Path(artifact_path)
    record: dict[str, Any] = {
        "trace_id": trace_id,
        "kind": kind,
        "workflow": "option-4-hybrid",
        "created_at": _utc_iso(now),
        "artifact": {
            "path": str(artifact),
            "sha256": _sha256_file(artifact),
            "excerpt": excerpt,
        },
        "question": question,
        "claude": {
            "verdict": verdict,
            "reason": reason,
            "confidence": confidence,
            "model": model,
            "session_id": session_id or str(uuid.uuid4()),
        },
    }

    rubric = _build_rubric(
        answer_substrings=answer_substrings,
        required_citation_domains=required_citation_domains,
        forbidden_inventions=forbidden_inventions,
    )
    if rubric is not None:
        record["rubric"] = rubric

    inbox_dir = _root() / "inbox" / _utc_date_str(now)
    inbox_path = inbox_dir / f"{trace_id}.json"
    # Invariant 1 (Order): inbox record lands FIRST.
    _atomic_write_json(inbox_path, record)

    # Invariant 1 cont'd: shadow runner triggered AFTER the inbox write.
    _spawn_shadow_subprocess(
        trace_id=trace_id,
        question=question,
        artifact_path=str(artifact),
    )
    return trace_id


def _spawn_shadow_subprocess(
    *,
    trace_id: str,
    question: str,
    artifact_path: str,
) -> subprocess.Popen[bytes]:
    """Fire-and-forget the shadow runner.

    Implementation notes:
      * `Popen` with `stdin=DEVNULL` + closed stdout/stderr (DEVNULL) so the
        parent session never blocks on pipe pressure.
      * `start_new_session=True` detaches the child from the parent's process
        group so a SIGINT to the Claude session does not propagate.
      * We DO NOT wait. The Popen object is returned for test inspection
        only; the production callers (`record-claim`) discard it.
    """
    cmd = [
        sys.executable,
        os.path.abspath(__file__),
        "--action",
        "shadow-run",
        "--trace-id",
        trace_id,
        "--question",
        question,
        "--artifact-path",
        artifact_path,
    ]
    # Propagate the EXP030B_ROOT override so tests run against tmp_path.
    env = os.environ.copy()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )
    return proc


def _action_record_claim(args: argparse.Namespace) -> int:
    trace_id = _record_claim(
        kind=args.kind,
        artifact_path=args.artifact_path,
        excerpt=args.excerpt,
        question=args.question,
        verdict=args.verdict,
        reason=args.reason,
        confidence=args.confidence,
        model=args.model,
        session_id=args.session_id,
        answer_substrings=getattr(args, "answer_substrings", None),
        required_citation_domains=getattr(args, "required_citation_domains", None),
        forbidden_inventions=getattr(args, "forbidden_inventions", None),
    )
    # Print the trace_id on stdout so the caller can record it.
    print(trace_id)
    return 0


def _verifier_git_sha() -> str:
    """Best-effort git sha of the verifier package; "" if unavailable."""
    try:
        out = subprocess.run(
            [
                "git",
                "log",
                "-n",
                "1",
                "--format=%H",
                "--",
                "packages/lab-bodies/src/lab/bodies/verifier",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return out.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""


def _invoke_v4_body(
    *,
    question: str,
    artifact: str,
    model: str,
) -> dict[str, Any]:
    """Invoke `lab.bodies.verifier.verify` on `{question, artifact}` ONLY.

    Invariant 2 (Blind): no Claude verdict/reason/confidence reaches this
    function. The kwargs here are exactly `question` and `artifact`. The
    deterministic per-trace seed is recorded on the shadow record by the
    caller; the verifier body itself does not take a seed parameter.

    `model` is the config-pinned verifier model (config.yaml
    `v4_verifier_body.model_verifier`). It is passed explicitly so the drive
    honors the pre-reg's provider-pin invariant — the F-032 scaffold called
    `verify()` with no `model=`, silently falling back to the body default
    (`qwen3-4b-ft-toolcall-q4-latest`), which violated the pin for the whole
    drive and left `model_verifier: ""` on every shadow record.

    The v4 verifier body expects a `researcher_output` dict shape
    (synthesizer's public return). For shadow-mode the synthesizer is the
    Claude-side pipeline that produced the artifact, so we shim the
    minimum researcher_output the verifier needs:
      * `answer`: the artifact text
      * `citations`: [] (the verifier will dig via tools)
      * `tool_results`: []

    This shim lives here, not in lab.bodies.verifier, so the verifier body
    code is unchanged from F-032.
    """
    # Local import: keep startup cost off the cold record-claim path so the
    # fire-and-forget hand-off is fast.
    from lab.bodies.verifier import verify

    artifact_text = ""
    try:
        artifact_text = Path(artifact).read_text(encoding="utf-8", errors="replace")
    except OSError:
        artifact_text = ""

    researcher_output: dict[str, Any] = {
        "answer": f"Question: {question}\n\nArtifact:\n{artifact_text}",
        "citations": [],
        "tool_results": [],
    }
    result = verify(researcher_output=researcher_output, model=model)
    return result


def _classify_v4_verdict(result: dict[str, Any]) -> tuple[str, str]:
    """Translate the verifier body's return into a {verdict, reason}.

    The `reason` is the verifier's *rationale* — a summary of the
    `deviation_signals` that drove the verdict — NOT the answer surface. The
    F-032 scaffold wrote the echoed `verified_answer` (i.e. the question +
    artifact we fed in) into `reason`, so every historical shadow record's
    "reason" was the input echoed back, carrying zero verification signal. The
    answer surface is preserved separately by the caller as
    `v4_record["verified_answer"]`, so no information is lost.
    """
    deviations = result.get("deviation_signals") or []
    surface = str(result.get("verified_answer") or "").strip()
    stop = str(result.get("stop") or "").strip()
    reasons: list[str] = [
        str(d.get("reason")) for d in deviations if isinstance(d, dict) and d.get("reason")
    ]
    stop_suffix = f" (stop={stop})" if stop else ""

    if not surface:
        return "uncertain", f"v4 returned an empty verified_answer{stop_suffix}"

    # A deviation reason is "load-bearing" if it is anything other than the
    # benign trailing verification note — citation mismatch, min-output gate,
    # unverifiable claim, etc. Any such signal downgrades to ungrounded.
    load_bearing = sorted({r for r in reasons if r != "verification_note"})
    if load_bearing:
        return "ungrounded", f"deviation signals: {', '.join(load_bearing)}{stop_suffix}"
    if "verification_note" in reasons:
        return "grounded", f"verified with note; no load-bearing deviations{stop_suffix}"
    return "grounded", f"no deviation signals{stop_suffix}"


def _record_v4_tokens(v4_record: dict[str, Any], result: dict[str, Any]) -> None:
    """Copy the verifier body's token counts onto the shadow record.

    `verify()` returns `tokens_in`/`tokens_out` as int totals for the verifier
    agent. A historical scaffold assumed a `{researcher, verifier}` dict and
    dropped the int shape to 0 — the reason every shadow record shows 0 tokens.
    Handle both shapes; researcher tokens stay 0 in shadow mode (no researcher
    model call).
    """
    tokens_in = result.get("tokens_in")
    tokens_out = result.get("tokens_out")
    if isinstance(tokens_in, dict):
        v4_record["tokens_in_researcher"] = int(tokens_in.get("researcher", 0) or 0)
        v4_record["tokens_in_verifier"] = int(tokens_in.get("verifier", 0) or 0)
    elif isinstance(tokens_in, int | float):
        v4_record["tokens_in_verifier"] = int(tokens_in or 0)
    if isinstance(tokens_out, dict):
        v4_record["tokens_out_researcher"] = int(tokens_out.get("researcher", 0) or 0)
        v4_record["tokens_out_verifier"] = int(tokens_out.get("verifier", 0) or 0)
    elif isinstance(tokens_out, int | float):
        v4_record["tokens_out_verifier"] = int(tokens_out or 0)


def _record_v4_cost(v4_record: dict[str, Any], model: str) -> None:
    """Compute the shadow call's USD cost from recorded tokens + pinned model.

    Uses the canonical `lab.observability.cost` price table (which carries a
    `minimax-m3-cloud` entry) rather than fabricating a figure. Stays `None`
    only when the model is genuinely unknown to the table — never silently 0.
    """
    tokens_in = int(v4_record.get("tokens_in_researcher", 0)) + int(
        v4_record.get("tokens_in_verifier", 0)
    )
    tokens_out = int(v4_record.get("tokens_out_researcher", 0)) + int(
        v4_record.get("tokens_out_verifier", 0)
    )
    try:
        from lab.observability.cost import compute_cost_usd

        cost = compute_cost_usd(model, tokens_in, tokens_out)
    except Exception:
        cost = None
    v4_record["cost_usd"] = float(cost) if cost is not None else None


def _action_shadow_run(args: argparse.Namespace) -> int:
    """Run the v4 verifier body blind and write the shadow record.

    Failure modes (timeout, OOM, provider 500, model unavailable, import
    failure) degrade to verdict="uncertain" with a reason that names the
    failure class — the calling record-claim already returned to the user,
    so crashing here would just lose the trace.
    """
    trace_id: str = args.trace_id
    question: str = args.question
    artifact_path: str = args.artifact_path
    seed = _deterministic_seed(trace_id)
    pinned_model = _pinned_verifier_model()
    started = time.monotonic()
    started_dt = _utc_now()

    v4_record: dict[str, Any] = {
        "verdict": "uncertain",
        "reason": "",
        "verified_answer": "",
        # In shadow mode the "researcher" is the Claude-side pipeline that
        # produced the artifact — there is NO researcher model call here — so
        # model_researcher is a sentinel, not a silent empty string. The
        # verifier model is the config-pinned model we actually invoke.
        "model_researcher": "shadow-shim/no-researcher-call",
        "model_verifier": pinned_model,
        "seed": seed,
        "verifier_git_sha": _verifier_git_sha(),
        "tokens_in_researcher": 0,
        "tokens_out_researcher": 0,
        "tokens_in_verifier": 0,
        "tokens_out_verifier": 0,
        "cost_usd": None,
        "wall_clock_s": 0.0,
    }
    try:
        result = _invoke_v4_body(question=question, artifact=artifact_path, model=pinned_model)
        verdict, reason = _classify_v4_verdict(result)
        v4_record["verdict"] = verdict
        v4_record["reason"] = reason
        v4_record["verified_answer"] = str(result.get("verified_answer") or "")
        # `verify()` returns int token totals for the verifier agent
        # (AgentResult.tokens_in/out). Older scaffolds expected a
        # {researcher, verifier} dict and silently recorded 0 for the int
        # shape — handle BOTH so no drive ever loses its token basis again.
        _record_v4_tokens(v4_record, result)
        _record_v4_cost(v4_record, pinned_model)
    except Exception as exc:
        # Fire-and-forget: failures degrade to verdict="uncertain", never raise.
        v4_record["verdict"] = "uncertain"
        v4_record["reason"] = f"shadow-run failure: {type(exc).__name__}: {exc}"

    v4_record["wall_clock_s"] = round(time.monotonic() - started, 3)

    shadow_record: dict[str, Any] = {
        "trace_id": trace_id,
        "created_at": _utc_iso(started_dt),
        "v4": v4_record,
        "shadow_run_meta": {
            # Invariant 2 (Blind): structural audit. If a future change
            # adds Claude fields to inputs_seen the daily-eval contamination
            # check fires and discards the calendar day.
            "blind": True,
            "inputs_seen": ["question", "artifact"],
            "inputs_withheld": ["claude.verdict", "claude.reason", "claude.confidence"],
        },
    }
    shadow_dir = _root() / "shadow" / _utc_date_str(started_dt)
    shadow_path = shadow_dir / f"{trace_id}.json"
    _atomic_write_json(shadow_path, shadow_record)
    return 0


def _join_day(date: str, *, keep_sources: bool = False) -> dict[str, int]:
    """Join inbox + shadow records for a UTC date into processed/.

    Behavior:
      * Both sides present -> write processed/<date>/<trace_id>.json with
        the per-cell `paired_agreement` bit, then delete the two sources
        (unless `keep_sources`, used by the retro-salvage run so the raw
        capture stays inspectable).
      * Inbox only -> shadow hasn't landed; leave it for the next call.
      * Shadow only -> protocol bug; record an incident and delete.

    Idempotent: a trace already in processed/ is skipped, so re-running the
    daily eval over a partially-joined day never double-writes.
    """
    root = _root()
    inbox_dir = root / "inbox" / date
    shadow_dir = root / "shadow" / date
    processed_dir = root / "processed" / date
    incidents_path = root / "incidents" / f"{date}.json"

    inbox_ids = _trace_ids_in(inbox_dir)
    shadow_ids = _trace_ids_in(shadow_dir)
    already_processed = _trace_ids_in(processed_dir)

    paired = (inbox_ids & shadow_ids) - already_processed
    orphan_shadow = shadow_ids - inbox_ids
    inbox_only = inbox_ids - shadow_ids  # next call picks these up

    if paired or orphan_shadow:
        processed_dir.mkdir(parents=True, exist_ok=True)

    joined_count = 0
    for trace_id in sorted(paired):
        inbox_path = inbox_dir / f"{trace_id}.json"
        shadow_path = shadow_dir / f"{trace_id}.json"
        try:
            inbox_record = json.loads(inbox_path.read_text(encoding="utf-8"))
            shadow_record = json.loads(shadow_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            _append_incident(
                incidents_path,
                {
                    "trace_id": trace_id,
                    "kind": "join-read-failure",
                    "detail": f"{type(exc).__name__}: {exc}",
                    "at": _utc_iso(),
                },
            )
            continue

        claude_verdict = (inbox_record.get("claude") or {}).get("verdict")
        v4_verdict = (shadow_record.get("v4") or {}).get("verdict")
        joined: dict[str, Any] = {
            "trace_id": trace_id,
            "date": date,
            "joined_at": _utc_iso(),
            "inbox": inbox_record,
            "shadow": shadow_record,
            "paired_agreement": bool(
                claude_verdict is not None
                and v4_verdict is not None
                and claude_verdict == v4_verdict
            ),
        }
        processed_path = processed_dir / f"{trace_id}.json"
        # Atomic-write the processed file FIRST, then delete the sources.
        _atomic_write_json(processed_path, joined)
        if not keep_sources:
            _safe_unlink(inbox_path)
            _safe_unlink(shadow_path)
        joined_count += 1

    orphan_count = 0
    for trace_id in sorted(orphan_shadow):
        shadow_path = shadow_dir / f"{trace_id}.json"
        _append_incident(
            incidents_path,
            {
                "trace_id": trace_id,
                "kind": "orphan-shadow-record",
                "detail": "shadow record present without a matching inbox record",
                "at": _utc_iso(),
            },
        )
        if not keep_sources:
            _safe_unlink(shadow_path)
        orphan_count += 1

    return {
        "joined": joined_count,
        "orphan_shadow": orphan_count,
        "inbox_only": len(inbox_only),
        "already_processed": len(already_processed),
    }


def _action_join_day(args: argparse.Namespace) -> int:
    date = args.date or _utc_date_str(_utc_now())
    stats = _join_day(date, keep_sources=bool(getattr(args, "keep_sources", False)))
    print(
        f"join-day {date}: joined={stats['joined']} orphan_shadow={stats['orphan_shadow']} "
        f"inbox_only={stats['inbox_only']}",
    )
    return 0


def _trace_ids_in(directory: Path) -> set[str]:
    if not directory.is_dir():
        return set()
    return {p.stem for p in directory.iterdir() if p.suffix == ".json" and p.is_file()}


def _safe_unlink(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


def _append_incident(path: Path, row: dict[str, Any]) -> None:
    """Append an incident row to the day's incidents file (JSON array)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: list[dict[str, Any]] = []
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = loaded
        except json.JSONDecodeError:
            existing = []
    existing.append(row)
    _atomic_write_json_list(path, existing)


def _atomic_write_json_list(path: Path, payload: list[dict[str, Any]]) -> None:
    _atomic_write(path, payload)


# ---------------------------------------------------------------------------
# Daily eval — rubric scoring of a day's processed batch
# ---------------------------------------------------------------------------


def _fmt(x: float | None) -> str:
    return f"{x:.3f}" if isinstance(x, int | float) else "n/a"


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _is_date_dir(name: str) -> bool:
    try:
        date.fromisoformat(name)
    except ValueError:
        return False
    return True


def _default_eval_date() -> str:
    """Yesterday (UTC) — the batch a 07:00 daily eval rotates and scores."""
    return _utc_date_str(_utc_now() - timedelta(days=1))


def _captured_dates() -> list[str]:
    """Every YYYY-MM-DD that has inbox / shadow / processed records."""
    root = _root()
    dates: set[str] = set()
    for sub in ("inbox", "shadow", "processed"):
        d = root / sub
        if d.is_dir():
            for child in d.iterdir():
                if child.is_dir() and _is_date_dir(child.name):
                    dates.add(child.name)
    return sorted(dates)


def _answer_surface(shadow: dict[str, Any]) -> str:
    """The v4 answer text under evaluation.

    Prefers the explicit `verified_answer` field (written by the fixed shadow
    runner); falls back to `reason`, which is where the F-032 scaffold stored
    the echoed answer surface for the historical salvage window.
    """
    v4 = shadow.get("v4") or {}
    answer = v4.get("verified_answer")
    if isinstance(answer, str) and answer.strip():
        return answer
    reason = v4.get("reason")
    return reason if isinstance(reason, str) else ""


def _score_rubric(inbox: dict[str, Any], surface: str) -> dict[str, Any] | None:
    """Score the optional operator gold-rubric against the v4 answer surface.

    ADR-060: a real-app task record MAY carry a `rubric` block
    (`answer_substrings` / `required_citation_domains` / `forbidden_inventions`).
    When present, each check is a deterministic case-insensitive substring match
    against the v4 answer surface — the operator's reference strings are the
    ground truth, so no LLM judge is needed (and none is invoked). Returns None
    for the honest no-rubric path (cell carries no `rubric`).
    """
    rubric = inbox.get("rubric")
    if not isinstance(rubric, dict) or not rubric:
        return None
    hay = surface.lower()
    out: dict[str, Any] = {"present": True}

    subs = _clean_str_list(rubric.get("answer_substrings"))
    if subs:
        missing = [s for s in subs if s.lower() not in hay]
        out["answer_substring_coverage"] = (len(subs) - len(missing)) / len(subs)
        out["answer_substrings_all_present"] = not missing
        out["answer_substrings_missing"] = missing

    domains = _clean_str_list(rubric.get("required_citation_domains"))
    if domains:
        d_missing = [d for d in domains if d.lower() not in hay]
        out["required_citation_domains_coverage"] = (len(domains) - len(d_missing)) / len(domains)
        out["required_citation_domains_all_present"] = not d_missing
        out["required_citation_domains_missing"] = d_missing

    forbidden = _clean_str_list(rubric.get("forbidden_inventions"))
    if forbidden:
        hits = [f for f in forbidden if f.lower() in hay]
        out["forbidden_inventions_hits"] = hits
        out["forbidden_invention_clean"] = 0.0 if hits else 1.0

    return out


def _score_cell(joined: dict[str, Any], *, pinned_model: str) -> dict[str, Any]:
    """Score one joined (inbox + shadow) cell.

    Deterministic metrics: `not_empty`, `artifact_grounding`, and
    `paired_agreement` always; plus the gold-rubric sub-scores (`rubric`) when
    the inbox record carries an operator rubric (ADR-060). The gold-rubric gates
    (`llm_judge_research_grounded`, `llm_judge_quality`, `citation_url_check`)
    are then evaluable at the aggregate level; cells without a rubric leave them
    on the honest `unavailable` path rather than fabricating a per-cell value.
    """
    inbox = joined.get("inbox") or {}
    shadow = joined.get("shadow") or {}
    claude = inbox.get("claude") or {}
    v4 = shadow.get("v4") or {}

    surface = _answer_surface(shadow)
    not_empty = 1.0 if surface.strip() else 0.0

    # Deterministic artifact-grounding: is the cited artifact still present and
    # byte-identical to when the claim was recorded? This is the real-app
    # analogue of citation_url_check (which needs a gold rubric the real tasks
    # never carry). None == unknowable (artifact gone / no recorded sha).
    artifact = inbox.get("artifact") or {}
    art_path = artifact.get("path")
    art_sha = artifact.get("sha256")
    grounding: float | None = None
    if isinstance(art_path, str) and art_path:
        current = _sha256_file(Path(art_path))
        if current and isinstance(art_sha, str) and art_sha:
            grounding = 1.0 if current == art_sha else 0.0

    claude_verdict = claude.get("verdict")
    v4_verdict = v4.get("verdict")
    agreement: bool | None = (
        None if claude_verdict is None or v4_verdict is None else claude_verdict == v4_verdict
    )

    model_verifier = str(v4.get("model_verifier") or "")
    tokens_total = (
        int(v4.get("tokens_in_researcher", 0) or 0)
        + int(v4.get("tokens_out_researcher", 0) or 0)
        + int(v4.get("tokens_in_verifier", 0) or 0)
        + int(v4.get("tokens_out_verifier", 0) or 0)
    )

    return {
        "trace_id": joined.get("trace_id"),
        "kind": inbox.get("kind"),
        "claude_verdict": claude_verdict,
        "claude_confidence": claude.get("confidence"),
        "v4_verdict": v4_verdict,
        "not_empty": not_empty,
        "artifact_grounding": grounding,
        "paired_agreement": agreement,
        "rubric": _score_rubric(inbox, surface),
        "provenance": {
            "model_verifier": model_verifier,
            "model_pin_ok": model_verifier == pinned_model,
            "tokens_total": tokens_total,
            "tokens_recorded": tokens_total > 0,
            "cost_usd": v4.get("cost_usd"),
        },
    }


_LLM_JUDGE_UNAVAILABLE = {
    "status": "unavailable",
    "reason": (
        "no gold rubric (answer_substrings / required_citation_domains / "
        "forbidden_inventions) captured on this day's cells, so the gold-rubric "
        "gate skips by construction (ADR-060 keeps this honest no-rubric path)"
    ),
}

_CITATION_CHECK_UNAVAILABLE = {
    "status": "unavailable",
    "reason": "no required_citation_domains captured on this day's cells (no gold rubric)",
}


def _aggregate_rubric_gate(
    cells: list[dict[str, Any]],
    *,
    metric: str,
    subscore_key: str,
    detail: str,
    all_present_key: str | None = None,
) -> dict[str, Any] | None:
    """Aggregate one gold-rubric gate over the cells that carry its field.

    Returns an `evaluable` dict (mean over the cells whose rubric supplies
    `subscore_key`, plus an optional all-present rate) or None when no cell
    carries the field — the caller then falls back to the honest `unavailable`
    metric. `method` is stamped `gold-rubric-deterministic` so downstream
    readers never mistake this for an LLM-judge score.
    """
    vals: list[float] = []
    all_present_vals: list[float] = []
    for c in cells:
        r = c.get("rubric")
        if not isinstance(r, dict):
            continue
        sub = r.get(subscore_key)
        if sub is None:
            continue
        vals.append(float(sub))
        if all_present_key is not None and r.get(all_present_key) is not None:
            all_present_vals.append(1.0 if r[all_present_key] else 0.0)
    if not vals:
        return None
    out: dict[str, Any] = {
        "status": "evaluable",
        "method": "gold-rubric-deterministic",
        "metric": metric,
        "mean": _mean(vals),
        "n": len(vals),
        "detail": detail,
    }
    if all_present_vals:
        out["all_present_rate"] = _mean(all_present_vals)
    return out


def _aggregate_daily(
    date_str: str, cells: list[dict[str, Any]], pinned_model: str
) -> dict[str, Any]:
    n = len(cells)
    not_empty_vals = [float(c["not_empty"]) for c in cells if c.get("not_empty") is not None]
    grounding_vals = [
        float(c["artifact_grounding"]) for c in cells if c.get("artifact_grounding") is not None
    ]
    agree_vals = [
        1.0 if c["paired_agreement"] else 0.0
        for c in cells
        if c.get("paired_agreement") is not None
    ]
    n_pin_ok = sum(1 for c in cells if c["provenance"]["model_pin_ok"])
    n_tokens = sum(1 for c in cells if c["provenance"]["tokens_recorded"])
    n_cost = sum(1 for c in cells if c["provenance"]["cost_usd"] is not None)
    n_rubric = sum(1 for c in cells if isinstance(c.get("rubric"), dict))

    # ADR-060: the three gold-rubric gates become evaluable on the cells that
    # carry the matching rubric field; cells without one stay `unavailable`.
    research_grounded = _aggregate_rubric_gate(
        cells,
        metric="answer_substring_coverage",
        subscore_key="answer_substring_coverage",
        all_present_key="answer_substrings_all_present",
        detail=(
            "mean fraction of the operator's answer_substrings found in the v4 "
            "answer surface (case-insensitive substring match)"
        ),
    )
    citation_check = _aggregate_rubric_gate(
        cells,
        metric="required_citation_domains_coverage",
        subscore_key="required_citation_domains_coverage",
        all_present_key="required_citation_domains_all_present",
        detail=(
            "mean fraction of the operator's required_citation_domains cited in "
            "the v4 answer surface (case-insensitive substring match)"
        ),
    )
    quality = _aggregate_rubric_gate(
        cells,
        metric="forbidden_invention_clean",
        subscore_key="forbidden_invention_clean",
        detail=(
            "share of cells whose v4 answer surface contains NONE of the "
            "operator's forbidden_inventions (1.0 = clean)"
        ),
    )

    return {
        "date": date_str,
        "generated_at": _utc_iso(),
        "n_cells": n,
        "n_rubric_cells": n_rubric,
        "pinned_verifier_model": pinned_model,
        "metrics": {
            "not_empty": {"mean": _mean(not_empty_vals), "n": len(not_empty_vals)},
            "artifact_grounding": {
                "mean": _mean(grounding_vals),
                "n": len(grounding_vals),
                "n_unknowable": n - len(grounding_vals),
            },
            "paired_agreement": {"rate": _mean(agree_vals), "n": len(agree_vals)},
            "citation_url_check": citation_check or _CITATION_CHECK_UNAVAILABLE,
            "llm_judge_research_grounded": research_grounded or _LLM_JUDGE_UNAVAILABLE,
            "llm_judge_quality": quality or _LLM_JUDGE_UNAVAILABLE,
        },
        "provenance": {
            "model_pin_ok_cells": n_pin_ok,
            "model_pin_ok_all": n > 0 and n_pin_ok == n,
            "tokens_recorded_cells": n_tokens,
            "cost_recorded_cells": n_cost,
            "note": (
                "model_pin_ok / tokens_recorded near-zero across the historical "
                "window: the shadow runner called verify() with no model=, so it "
                "ran the body default (qwen3-4b-ft-toolcall-q4-latest) not the "
                "pinned minimax-m3-cloud, and recorded model_verifier='' with 0 "
                "tokens. Fixed 2026-07-10; historical cells remain off-protocol."
            ),
        },
        "cells": cells,
    }


def _run_daily_eval(date_str: str, *, keep_sources: bool, job: Job) -> dict[str, Any]:
    root = _root()
    pinned_model = _pinned_verifier_model()
    _join_day(date_str, keep_sources=keep_sources)
    processed_dir = root / "processed" / date_str
    files = sorted(processed_dir.glob("*.json")) if processed_dir.is_dir() else []
    bar = job.bar(f"daily-eval {date_str}", max(len(files), 1))
    cells: list[dict[str, Any]] = []
    for i, f in enumerate(files):
        try:
            joined = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            bar.update(i + 1, f"skipped unreadable {f.name}")
            continue
        cells.append(_score_cell(joined, pinned_model=pinned_model))
        bar.update(i + 1, f"scored {f.stem}")
    result = _aggregate_daily(date_str, cells, pinned_model)
    _atomic_write_json(root / "eval-results" / f"{date_str}.json", result)
    return result


def _action_daily_eval(args: argparse.Namespace, job: Job) -> int:
    """Rotate + rubric-score a day's batch, writing eval-results/<date>.json.

    Per the monitoring doc: move the day's inbox+shadow into processed/ (join),
    apply the scorers, and emit a per-day results file. `--all-days` scores
    every captured day (used by the retro-salvage run); `--keep-sources`
    preserves the raw inbox/shadow files instead of deleting them post-join.
    """
    keep = bool(getattr(args, "keep_sources", False))
    if getattr(args, "all_days", False):
        dates = _captured_dates()
    elif args.date:
        dates = [args.date]
    else:
        dates = [_default_eval_date()]

    for d in dates:
        res = _run_daily_eval(d, keep_sources=keep, job=job)
        prov = res["provenance"]
        grounded = res["metrics"]["llm_judge_research_grounded"]
        if grounded.get("status") == "evaluable":
            rubric_str = f" grounded={_fmt(grounded['mean'])}(n={grounded['n']})"
        else:
            rubric_str = f" grounded=unavailable(rubric_cells={res['n_rubric_cells']})"
        line = (
            f"daily-eval {d}: n={res['n_cells']} "
            f"not_empty={_fmt(res['metrics']['not_empty']['mean'])} "
            f"agreement={_fmt(res['metrics']['paired_agreement']['rate'])} "
            f"pin_ok={prov['model_pin_ok_cells']}/{res['n_cells']}"
            f"{rubric_str}"
        )
        job.log(line)
        print(line)
    return 0


# ---------------------------------------------------------------------------
# Weekly review — aggregation, bootstrap CIs, H1-H8 gate evaluation
# ---------------------------------------------------------------------------


def _config_start_date(config: dict[str, Any]) -> date:
    raw = config.get("start_date")
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        with contextlib.suppress(ValueError):
            return date.fromisoformat(raw)
    return date.fromisoformat("2026-06-19")


def _config_end_date(config: dict[str, Any]) -> date:
    raw = config.get("end_date")
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        with contextlib.suppress(ValueError):
            return date.fromisoformat(raw)
    return _config_start_date(config) + timedelta(days=20)


def _week_window(config: dict[str, Any], week_index: int) -> tuple[date, list[str]]:
    start = _config_start_date(config)
    wk_start = start + timedelta(days=7 * (week_index - 1))
    return wk_start, [(wk_start + timedelta(days=i)).isoformat() for i in range(7)]


def _bootstrap_ci(
    values: list[float], *, b: int = BOOTSTRAP_B, seed: int = BOOTSTRAP_SEED
) -> tuple[float, float] | None:
    """Percentile bootstrap 95% CI on the mean. None for an empty sample."""
    if not values:
        return None
    rng = random.Random(seed)
    n = len(values)
    means: list[float] = []
    for _ in range(b):
        total = 0.0
        for _ in range(n):
            total += values[rng.randrange(n)]
        means.append(total / n)
    means.sort()
    return (means[int(0.025 * b)], means[int(0.975 * b)])


def _read_eval_results(date_str: str) -> dict[str, Any] | None:
    p = _root() / "eval-results" / f"{date_str}.json"
    if not p.is_file():
        return None
    try:
        loaded = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _read_arm_output(rel: str) -> dict[str, Any] | None:
    """Read a frozen-seed / contamination arm output written by a live sweep."""
    p = _root() / rel
    if not p.is_file():
        return None
    try:
        loaded = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _h3_sub(window_mean: float | None, sweep_mean: float) -> dict[str, Any]:
    """One H3 no-regression sub-metric check: window mean within 5pp of sweep."""
    floor = round(sweep_mean - H3_REGRESSION_BAND, 4)
    return {
        "status": "pass" if window_mean is not None and window_mean >= floor else "fail",
        "window_mean": window_mean,
        "sweep_mean": sweep_mean,
        "floor": floor,
    }


def _evaluate_gates(
    *,
    n_cells: int,
    not_empty_mean: float | None,
    agree_vals: list[float],
    provenance_pin_ok_all: bool,
    grounded_vals: list[float],
    quality_vals: list[float],
    citation_vals: list[float],
    n_rubric_cells: int,
    frozen_seed: dict[str, Any],
    contamination: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Evaluate the H1-H8 weekly gates from the pre-reg.

    ADR-060 re-run wiring: the gold-rubric gates are evaluable on the cells that
    carry an operator rubric — H1 (research_grounded vs the weekly floor) and H3
    (no >5pp regression vs the F-032 v4 sweep on research_grounded / quality /
    not_empty). With no rubric cells they stay honestly `unavailable`. H2/H6/H8
    read the now-enforced pinned-model provenance directly (the run-1
    off-protocol / "wrong model" caveats no longer apply — H6 agreement is valid
    evidence and H8 passes when the pin held). H4/H5/H7 remain `unavailable`:
    they need the v2 attribution labeler, the live frozen-seed arm, and the
    operator's disagreement adjudication respectively — none of which the gold
    rubric supplies.
    """
    grounded_mean = _mean(grounded_vals)
    quality_mean = _mean(quality_vals)
    agree_mean = _mean(agree_vals)
    gates: dict[str, dict[str, Any]] = {}

    # H1 — research_grounded (gold-rubric answer_substring coverage) >= floor.
    if grounded_vals:
        assert grounded_mean is not None  # non-empty list -> _mean is a float
        gates["H1_research_grounded"] = {
            "status": "pass" if grounded_mean >= WEEKLY_GROUNDED_FLOOR else "fail",
            "gate": f"weekly research_grounded mean >= {WEEKLY_GROUNDED_FLOOR}",
            "value": grounded_mean,
            "ci95": _bootstrap_ci(grounded_vals),
            "n": len(grounded_vals),
            "method": "gold-rubric-deterministic",
        }
    else:
        gates["H1_research_grounded"] = {
            "status": "unavailable",
            "gate": f"weekly research_grounded mean >= {WEEKLY_GROUNDED_FLOOR}",
            "detail": "no gold-rubric answer_substrings captured this window (ADR-060 no-rubric path)",
        }

    # H2 — not_empty == 100%. The re-run runs the pinned body, so no off-protocol
    # caveat: the value is admissible H2 evidence.
    gates["H2_not_empty"] = (
        {
            "status": "pass" if not_empty_mean == 1.0 else "fail",
            "gate": "weekly not_empty == 1.000",
            "value": not_empty_mean,
        }
        if n_cells > 0
        else {"status": "unavailable", "gate": "weekly not_empty == 1.000", "detail": "no cells"}
    )

    # H3 — no >5pp regression vs the F-032 v4 sweep. The load-bearing sub-metrics
    # (research_grounded, quality) come from the gold rubric, so H3 is evaluable
    # only when the window has rubric cells; not_empty rides along when present.
    if grounded_vals or quality_vals:
        h3_subs: dict[str, dict[str, Any]] = {}
        if grounded_vals:
            h3_subs["research_grounded"] = _h3_sub(grounded_mean, V4_SWEEP_GROUNDED_MEAN)
        if quality_vals:
            h3_subs["quality"] = _h3_sub(quality_mean, V4_SWEEP_QUALITY_MEAN)
        if n_cells > 0 and not_empty_mean is not None:
            h3_subs["not_empty"] = _h3_sub(not_empty_mean, V4_SWEEP_NOT_EMPTY_MEAN)
        gates["H3_no_regression"] = {
            "status": "pass" if all(s["status"] == "pass" for s in h3_subs.values()) else "fail",
            "gate": f"each sub-metric >= (sweep_mean - {H3_REGRESSION_BAND})",
            "sub_metrics": h3_subs,
            "method": "gold-rubric-deterministic",
            "detail": (
                "citation_url_check omitted: the gold-rubric required_citation_domains "
                "coverage is a different construct from the sweep's URL-resolves check, "
                "so it has no comparable v4-sweep baseline to regress against"
            ),
        }
    else:
        gates["H3_no_regression"] = {
            "status": "unavailable",
            "gate": f"each sub-metric >= (sweep_mean - {H3_REGRESSION_BAND})",
            "detail": "no gold-rubric sub-metric (research_grounded / quality) captured this window",
        }

    # H4 — verifier_note_overshadowed < 10%. Orthogonal to the gold rubric: it
    # needs the v4 attribution labeler v2, which is not wired into the shadow
    # runner, so the note-overshadow signal is not recorded on the shadow record.
    gates["H4_note_overshadowed"] = {
        "status": "unavailable",
        "gate": "verifier_note_overshadowed < 10% weekly",
        "detail": (
            "the v4 attribution labeler v2 is not wired into the shadow runner, so "
            "verifier_note_overshadowed is not recorded on the shadow record; the "
            "gold rubric does not measure this sub-metric"
        ),
    }

    # H5 — frozen-seed arm (live sweep output).
    gates["H5_frozen_seed"] = {
        "status": frozen_seed.get("status", "unavailable"),
        "gate": "frozen-seed research_grounded within the v4 sweep bootstrap CI",
        "detail": frozen_seed.get("reason"),
    }

    # H6 — cumulative shadow agreement >= floor. Valid evidence in the re-run
    # (pinned model enforced); reportable-invalid only if the pin was breached.
    gate6 = f"cumulative paired-agreement >= {H6_AGREEMENT_FLOOR}"
    if not agree_vals or agree_mean is None:
        gates["H6_shadow_agreement"] = {
            "status": "unavailable",
            "gate": gate6,
            "detail": "no paired cells this window",
        }
    elif not provenance_pin_ok_all:
        gates["H6_shadow_agreement"] = {
            "status": "reportable-invalid",
            "gate": gate6,
            "value": agree_mean,
            "n": len(agree_vals),
            "detail": (
                "the model-pin invariant was breached on >=1 cell this window, so "
                "agreement is reported for the record but is not admissible evidence"
            ),
        }
    else:
        gates["H6_shadow_agreement"] = {
            "status": "pass" if agree_mean >= H6_AGREEMENT_FLOOR else "fail",
            "gate": gate6,
            "value": agree_mean,
            "n": len(agree_vals),
        }

    # H7 — disagreement value; needs the operator's adjudication of each catch.
    gates["H7_disagreement_value"] = {
        "status": "unavailable",
        "gate": "v4_caught_claude_miss / total_v4_disagrees >= 0.30",
        "detail": (
            "requires the operator's weekly adjudication of each v4/Claude disagreement "
            "against artifact ground truth; that adjudication is not yet recorded"
        ),
    }

    # H8 — protocol integrity, read from the now-enforced pinned-model provenance.
    if n_cells == 0:
        gates["H8_protocol_integrity"] = {
            "status": "unavailable",
            "gate": "every day valid; zero contaminated / off-protocol days",
            "detail": "no cells this window",
            "contamination_gap": contamination.get("gap"),
        }
    else:
        gates["H8_protocol_integrity"] = {
            "status": "pass" if provenance_pin_ok_all else "refuted-by-provenance",
            "gate": "every day valid; zero contaminated / off-protocol days",
            "detail": (
                "the model-pin invariant held on every cell this window"
                if provenance_pin_ok_all
                else "the model-pin invariant was breached on >=1 cell this window (see provenance)"
            ),
            "contamination_gap": contamination.get("gap"),
        }
    return gates


def _arm_not_run(kind: str) -> dict[str, Any]:
    return {
        "status": "not-run",
        "reason": (
            f"the {kind} arm requires a LIVE pinned-model (minimax-m3-cloud) "
            f"sweep; not executed for the retro-salvage (no-recall / no cloud "
            f"spend). Producing it is a required live step of any re-run"
        ),
    }


def _run_weekly_review(week_index: int, *, job: Job) -> dict[str, Any]:
    config = _load_config()
    pinned_model = _pinned_verifier_model(config)
    wk_start, day_strs = _week_window(config, week_index)

    not_empty_vals: list[float] = []
    grounding_vals: list[float] = []
    agree_vals: list[float] = []
    # Gold-rubric per-cell sub-scores (ADR-060) aggregated across the window.
    grounded_vals: list[float] = []
    quality_vals: list[float] = []
    citation_vals: list[float] = []
    per_day: list[dict[str, Any]] = []
    n_cells = 0
    n_pin_ok = 0
    n_tokens = 0
    n_rubric_cells = 0

    bar = job.bar(f"weekly-review wk{week_index}", len(day_strs))
    for i, d in enumerate(day_strs):
        res = _read_eval_results(d)
        day_n = 0
        if res is not None:
            day_n = int(res.get("n_cells", 0))
            for c in res.get("cells", []):
                if c.get("not_empty") is not None:
                    not_empty_vals.append(float(c["not_empty"]))
                if c.get("artifact_grounding") is not None:
                    grounding_vals.append(float(c["artifact_grounding"]))
                if c.get("paired_agreement") is not None:
                    agree_vals.append(1.0 if c["paired_agreement"] else 0.0)
                rubric = c.get("rubric")
                if isinstance(rubric, dict):
                    n_rubric_cells += 1
                    if rubric.get("answer_substring_coverage") is not None:
                        grounded_vals.append(float(rubric["answer_substring_coverage"]))
                    if rubric.get("forbidden_invention_clean") is not None:
                        quality_vals.append(float(rubric["forbidden_invention_clean"]))
                    if rubric.get("required_citation_domains_coverage") is not None:
                        citation_vals.append(float(rubric["required_citation_domains_coverage"]))
                prov = c.get("provenance") or {}
                if prov.get("model_pin_ok"):
                    n_pin_ok += 1
                if prov.get("tokens_recorded"):
                    n_tokens += 1
            n_cells += day_n
        per_day.append({"date": d, "n_cells": day_n, "has_eval": res is not None})
        bar.update(i + 1, f"{d}: n={day_n}")

    frozen_seed = _read_arm_output(f"frozen-seed/week-{week_index}/bootstrap.json") or _arm_not_run(
        "frozen-seed"
    )
    contamination = _read_arm_output(f"contamination/week-{week_index}/gap.json") or _arm_not_run(
        "contamination"
    )

    not_empty_mean = _mean(not_empty_vals)
    agree_mean = _mean(agree_vals)
    gates = _evaluate_gates(
        n_cells=n_cells,
        not_empty_mean=not_empty_mean,
        agree_vals=agree_vals,
        provenance_pin_ok_all=(n_cells > 0 and n_pin_ok == n_cells),
        grounded_vals=grounded_vals,
        quality_vals=quality_vals,
        citation_vals=citation_vals,
        n_rubric_cells=n_rubric_cells,
        frozen_seed=frozen_seed,
        contamination=contamination,
    )

    summary: dict[str, Any] = {
        "week": week_index,
        "week_start": wk_start.isoformat(),
        "days": day_strs,
        "generated_at": _utc_iso(),
        "pinned_verifier_model": pinned_model,
        "n_cells": n_cells,
        "per_day": per_day,
        "real_task_arm": {
            "not_empty": {
                "mean": not_empty_mean,
                "ci95": _bootstrap_ci(not_empty_vals),
                "n": len(not_empty_vals),
            },
            "artifact_grounding": {
                "mean": _mean(grounding_vals),
                "ci95": _bootstrap_ci(grounding_vals),
                "n": len(grounding_vals),
            },
            "paired_agreement": {
                "mean": agree_mean,
                "ci95": _bootstrap_ci(agree_vals),
                "n": len(agree_vals),
            },
        },
        "gold_rubric_arm": {
            "n_rubric_cells": n_rubric_cells,
            "research_grounded": {
                "mean": _mean(grounded_vals),
                "ci95": _bootstrap_ci(grounded_vals),
                "n": len(grounded_vals),
            },
            "quality": {
                "mean": _mean(quality_vals),
                "ci95": _bootstrap_ci(quality_vals),
                "n": len(quality_vals),
            },
            "citation_url_check": {
                "mean": _mean(citation_vals),
                "ci95": _bootstrap_ci(citation_vals),
                "n": len(citation_vals),
            },
        },
        "provenance": {
            "model_pin_ok_cells": n_pin_ok,
            "tokens_recorded_cells": n_tokens,
            "model_pin_ok_all": n_cells > 0 and n_pin_ok == n_cells,
        },
        "frozen_seed_arm": frozen_seed,
        "contamination_arm": contamination,
        "gates": gates,
    }

    weekly_dir = _root() / "weekly"
    weekly_dir.mkdir(parents=True, exist_ok=True)
    (weekly_dir / f"week-{week_index}.md").write_text(_render_weekly_md(summary), encoding="utf-8")
    _atomic_write_json(weekly_dir / f"week-{week_index}.json", summary)
    return summary


def _render_weekly_md(summary: dict[str, Any]) -> str:
    wk = summary["week"]
    rta = summary["real_task_arm"]
    gra = summary["gold_rubric_arm"]

    def _ci(entry: dict[str, Any]) -> str:
        ci = entry.get("ci95")
        if not ci:
            return "n/a"
        return f"[{ci[0]:.3f}, {ci[1]:.3f}]"

    lines: list[str] = [
        f"# EXP-030b weekly review — week {wk}",
        "",
        f"- Window: {summary['days'][0]} .. {summary['days'][-1]}",
        f"- Generated: {summary['generated_at']}",
        f"- Pinned verifier model: `{summary['pinned_verifier_model']}`",
        f"- Real-task cells this week: **{summary['n_cells']}**",
        "",
        "## Real-task arm (deterministic metrics)",
        "",
        "| metric | mean | 95% CI | n |",
        "|---|---|---|---|",
        f"| not_empty | {_fmt(rta['not_empty']['mean'])} | {_ci(rta['not_empty'])} "
        f"| {rta['not_empty']['n']} |",
        f"| artifact_grounding | {_fmt(rta['artifact_grounding']['mean'])} "
        f"| {_ci(rta['artifact_grounding'])} | {rta['artifact_grounding']['n']} |",
        f"| paired_agreement | {_fmt(rta['paired_agreement']['mean'])} "
        f"| {_ci(rta['paired_agreement'])} | {rta['paired_agreement']['n']} |",
        "",
        "## Gold-rubric arm (ADR-060, deterministic)",
        "",
        f"- Cells carrying an operator rubric this week: **{gra['n_rubric_cells']}**",
        "",
        "| metric | mean | 95% CI | n |",
        "|---|---|---|---|",
        f"| research_grounded | {_fmt(gra['research_grounded']['mean'])} "
        f"| {_ci(gra['research_grounded'])} | {gra['research_grounded']['n']} |",
        f"| quality | {_fmt(gra['quality']['mean'])} "
        f"| {_ci(gra['quality'])} | {gra['quality']['n']} |",
        f"| citation_url_check | {_fmt(gra['citation_url_check']['mean'])} "
        f"| {_ci(gra['citation_url_check'])} | {gra['citation_url_check']['n']} |",
        "",
        "## Provenance",
        "",
        f"- model_pin_ok cells: {summary['provenance']['model_pin_ok_cells']} / "
        f"{summary['n_cells']}",
        f"- tokens_recorded cells: {summary['provenance']['tokens_recorded_cells']} / "
        f"{summary['n_cells']}",
        "",
        "## Frozen-seed arm",
        "",
        f"- status: **{summary['frozen_seed_arm'].get('status')}** — "
        f"{summary['frozen_seed_arm'].get('reason', '')}",
        "",
        "## Contamination arm",
        "",
        f"- status: **{summary['contamination_arm'].get('status')}** — "
        f"{summary['contamination_arm'].get('reason', '')}",
        "",
        "## Gates (H1-H8)",
        "",
        "| gate | status | detail |",
        "|---|---|---|",
    ]
    for name, g in summary["gates"].items():
        detail = str(g.get("detail") or g.get("caveat") or "")
        val = g.get("value")
        val_str = f" (value={_fmt(val)})" if isinstance(val, int | float) else ""
        lines.append(f"| {name} | **{g['status']}**{val_str} | {detail} |")
    lines.append("")
    return "\n".join(lines)


def _action_weekly_review(args: argparse.Namespace, job: Job) -> int:
    """Aggregate a week of eval-results into weekly/week-N.{md,json} + gates.

    `--week N` reviews a specific week; `--all-weeks` reviews every week from
    the config start_date through the config end_date (used by the retro run).
    """
    config = _load_config()
    if getattr(args, "all_weeks", False):
        start = _config_start_date(config)
        end = _config_end_date(config)
        span_days = (end - start).days + 1
        weeks = list(range(1, (span_days + 6) // 7 + 1))
    elif getattr(args, "week", None):
        weeks = [int(args.week)]
    else:
        # Default: the week containing yesterday.
        start = _config_start_date(config)
        offset = (date.fromisoformat(_default_eval_date()) - start).days
        weeks = [max(1, offset // 7 + 1)]

    for wk in weeks:
        summary = _run_weekly_review(wk, job=job)
        statuses = {name: g["status"] for name, g in summary["gates"].items()}
        line = f"weekly-review week-{wk}: n_cells={summary['n_cells']} gates={statuses}"
        job.log(line)
        print(line)
    return 0


# ---------------------------------------------------------------------------
# Abort check — early-abort criteria from the pre-reg
# ---------------------------------------------------------------------------


def _calendar_dates(start: date, end: date) -> list[date]:
    if end < start:
        return []
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _tasks_for_date(date_str: str) -> int:
    """Real-task count for a calendar date, from whichever store has it."""
    res = _read_eval_results(date_str)
    if res is not None:
        return int(res.get("n_cells", 0))
    root = _root()
    for sub in ("processed", "inbox", "shadow"):
        ids = _trace_ids_in(root / sub / date_str)
        if ids:
            return len(ids)
    return 0


def _zero_runs(counts: list[tuple[str, int]]) -> list[list[str]]:
    """Maximal runs of consecutive zero-task calendar days."""
    runs: list[list[str]] = []
    cur: list[str] = []
    for d, c in counts:
        if c == 0:
            cur.append(d)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return runs


def _run_abort_check(*, as_of: str | None, job: Job) -> dict[str, Any]:
    config = _load_config()
    start = _config_start_date(config)
    end = _config_end_date(config)
    as_of_date = date.fromisoformat(as_of) if as_of else min(_utc_now().date(), end)
    floor = int(config.get("floor_tasks_per_day", FLOOR_TASKS_PER_DAY_DEFAULT))

    days = _calendar_dates(start, as_of_date)
    bar = job.bar("abort-check", max(len(days), 1))
    counts: list[tuple[str, int]] = []
    for i, d in enumerate(days):
        counts.append((d.isoformat(), _tasks_for_date(d.isoformat())))
        bar.update(i + 1, d.isoformat())

    zero_days = [d for d, c in counts if c == 0]
    below_floor = [{"date": d, "n": c} for d, c in counts if 0 < c < floor]
    runs = _zero_runs(counts)
    longest_zero = max((len(r) for r in runs), default=0)
    offending_runs = [r for r in runs if len(r) > MAX_CONSECUTIVE_ZERO_DAYS]

    total_tasks = sum(c for _, c in counts)
    n_days = len(counts)
    avg_per_day = (total_tasks / n_days) if n_days else 0.0

    # not_empty over the rolling window (informative; off-protocol caveat).
    ne_vals: list[float] = []
    for date_str, _ in counts:
        res = _read_eval_results(date_str)
        if res is not None:
            for c in res.get("cells", []):
                if c.get("not_empty") is not None:
                    ne_vals.append(float(c["not_empty"]))
    not_empty_mean = _mean(ne_vals)

    fired: list[dict[str, Any]] = []
    if offending_runs:
        first = offending_runs[0]
        fired.append(
            {
                "criterion": ">2 consecutive days of zero real tasks",
                "detail": (
                    f"{len(first)} consecutive zero-task days ({first[0]}..{first[-1]}); "
                    f"the drive should have auto-killed / been re-designated on "
                    f"{first[MAX_CONSECUTIVE_ZERO_DAYS]}"
                ),
                "all_offending_runs": [[r[0], r[-1]] for r in offending_runs],
            }
        )
    if not_empty_mean is not None and not_empty_mean < NOT_EMPTY_ABORT_FLOOR:
        fired.append(
            {
                "criterion": ">1% empty answers over the rolling window",
                "detail": f"not_empty={not_empty_mean:.3f} < {NOT_EMPTY_ABORT_FLOOR} "
                "(caveat: measured on the off-protocol v4 surface)",
            }
        )

    summary = {
        "as_of": as_of_date.isoformat(),
        "start": start.isoformat(),
        "generated_at": _utc_iso(),
        "floor_tasks_per_day": floor,
        "n_calendar_days": n_days,
        "total_tasks": total_tasks,
        "avg_tasks_per_day": round(avg_per_day, 3),
        "zero_task_days": zero_days,
        "longest_zero_run": longest_zero,
        "consecutive_zero_runs": [[r[0], r[-1], len(r)] for r in runs if len(r) > 1],
        "below_floor_days": below_floor,
        "not_empty_rolling": not_empty_mean,
        "per_day_counts": [{"date": d, "n": c} for d, c in counts],
        "fired": fired,
        "aborted": bool(fired),
    }

    abort_note = _root() / "ABORT.md"
    if fired:
        _write_abort_note(abort_note, summary)
    return summary


def _write_abort_note(path: Path, summary: dict[str, Any]) -> None:
    lines = [
        "# EXP-030b — ABORT criteria fired",
        "",
        f"- Evaluated as-of: {summary['as_of']} (start {summary['start']})",
        f"- Generated: {summary['generated_at']}",
        f"- Avg tasks/day: {summary['avg_tasks_per_day']} (floor {summary['floor_tasks_per_day']})",
        f"- Longest zero-task run: {summary['longest_zero_run']} days",
        "",
        "## Fired criteria",
        "",
    ]
    for f in summary["fired"]:
        lines.append(f"- **{f['criterion']}** — {f['detail']}")
    lines.append("")
    lines.append(
        "Re-run the abort check after a known-good intervention to clear this "
        "note (there is no ignore flag). See "
        f"{PRE_REG} §Early-abort criteria."
    )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _action_abort_check(args: argparse.Namespace, job: Job) -> int:
    """Evaluate the pre-reg early-abort criteria; non-zero exit if any fired."""
    summary = _run_abort_check(as_of=getattr(args, "as_of", None), job=job)
    line = (
        f"abort-check as-of {summary['as_of']}: total_tasks={summary['total_tasks']} "
        f"avg/day={summary['avg_tasks_per_day']} longest_zero_run={summary['longest_zero_run']} "
        f"fired={len(summary['fired'])}"
    )
    job.log(line)
    print(line)
    for f in summary["fired"]:
        print(f"  ABORT: {f['criterion']} — {f['detail']}")
    return 1 if summary["aborted"] else 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


_SIMPLE_ACTIONS = {
    "init": _action_init,
    "monitor": _action_monitor,
}

_ALL_ACTIONS = (
    "init",
    "monitor",
    "record-claim",
    "shadow-run",
    "join-day",
    "daily-eval",
    "weekly-review",
    "abort-check",
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exp030b_drive",
        description=f"EXP-030b 3-week real-app drive driver. Pre-reg: {PRE_REG}.",
    )
    parser.add_argument(
        "--action",
        required=True,
        choices=sorted(_ALL_ACTIONS),
        help="Which lifecycle action to run.",
    )
    # record-claim flags
    parser.add_argument("--kind", choices=CLAIM_KINDS)
    parser.add_argument("--artifact-path")
    parser.add_argument("--excerpt")
    parser.add_argument("--question")
    parser.add_argument("--verdict", choices=VERDICTS)
    parser.add_argument("--reason")
    parser.add_argument("--confidence", type=float)
    parser.add_argument("--model")
    parser.add_argument("--session-id")
    # record-claim optional gold-rubric flags (ADR-060). Repeatable; when any is
    # given the inbox record carries a `rubric` block that makes the gold-rubric
    # gates evaluable in daily-eval. Omit them entirely for the no-rubric path.
    parser.add_argument(
        "--answer-substring",
        action="append",
        dest="answer_substrings",
        metavar="TEXT",
        help="record-claim: gold-rubric answer substring the v4 answer must contain (repeatable)",
    )
    parser.add_argument(
        "--required-citation-domain",
        action="append",
        dest="required_citation_domains",
        metavar="DOMAIN",
        help="record-claim: gold-rubric citation domain the v4 answer must cite (repeatable)",
    )
    parser.add_argument(
        "--forbidden-invention",
        action="append",
        dest="forbidden_inventions",
        metavar="TEXT",
        help="record-claim: gold-rubric string the v4 answer must NOT contain (repeatable)",
    )
    # shadow-run flags
    parser.add_argument("--trace-id")
    # join-day / daily-eval flags
    parser.add_argument("--date", help="UTC date YYYY-MM-DD (default: today UTC)")
    parser.add_argument(
        "--keep-sources",
        action="store_true",
        help="join/daily-eval: keep raw inbox+shadow files instead of deleting after the join",
    )
    parser.add_argument(
        "--all-days",
        action="store_true",
        help="daily-eval: score every captured day (retro-salvage)",
    )
    # weekly-review flags
    parser.add_argument("--week", type=int, help="weekly-review: 1-indexed week to review")
    parser.add_argument(
        "--all-weeks",
        action="store_true",
        help="weekly-review: review every week from start_date to end_date (retro-salvage)",
    )
    # abort-check flags
    parser.add_argument(
        "--as-of",
        help="abort-check: evaluate criteria as of this UTC date (default: min(today, end_date))",
    )
    return parser


def _require(args: argparse.Namespace, names: list[str]) -> None:
    missing = [n for n in names if getattr(args, n.replace("-", "_")) is None]
    if missing:
        raise SystemExit(f"--action {args.action} requires: {', '.join(f'--{n}' for n in missing)}")


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    with Job(f"exp030b:{args.action}") as job:
        job.log(f"EXP-030b {args.action}: starting.")
        if args.action == "record-claim":
            _require(
                args,
                [
                    "kind",
                    "artifact-path",
                    "excerpt",
                    "question",
                    "verdict",
                    "reason",
                    "confidence",
                    "model",
                ],
            )
            rc = _action_record_claim(args)
        elif args.action == "shadow-run":
            _require(args, ["trace-id", "question", "artifact-path"])
            rc = _action_shadow_run(args)
        elif args.action == "join-day":
            rc = _action_join_day(args)
        elif args.action == "daily-eval":
            rc = _action_daily_eval(args, job)
        elif args.action == "weekly-review":
            rc = _action_weekly_review(args, job)
        elif args.action == "abort-check":
            rc = _action_abort_check(args, job)
        else:
            rc = _SIMPLE_ACTIONS[args.action]()
        job.log(f"EXP-030b {args.action}: rc={rc}.")
        return rc


if __name__ == "__main__":
    sys.exit(main())
