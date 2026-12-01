"""Experiment pre-registration — validate a plan markdown and record git SHA.

A plan is "pre-registered" when:
  - The markdown contains every required section heading
  - It is committed to git (not dirty)
  - We record (slug, plan_path, plan_git_sha, pre_registered_at) in `experiments`

`lab exp register` enforces this; `lab sweep run --enforce-pre-registration` blocks
sweeps whose experiment row lacks a `plan_git_sha`.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg

from lab.core.settings import get_settings

# Section headings the plan must contain (case-insensitive, leading `## `).
REQUIRED_SECTIONS = (
    "hypothesis",
    "method",
    "success / failure criteria",
    "kill criteria",
)

# --------------------------------------------------------------------------- #
# Pre-registration numeric checks (audit reliability-rec-1 / P1-13).
#
# Three content checks layered on top of the section-heading + git-state gate:
#   (a) seed-count declaration  — the plan must declare an N≥8 seed plan, or
#       carry a written single-seed justification (ADR-004);
#   (b) contamination probe     — required only when the doc is FT-mix-adjacent
#       (mirrors preflight.check_dataset_overlap's dispatch-time semantics);
#   (c) BH-FDR declaration       — required only when the hypotheses section
#       declares >10 hypotheses (multiplicity control).
#
# GRANDFATHERING (hard requirement): these are enforced ONLY for docs whose
# frontmatter `created` date is on/after NUMERIC_CHECKS_EFFECTIVE_DATE. Every
# already-registered EXP predates that date and is untouched — EXP-014's gate
# refusal tonight is the cautionary tale for retroactive gate tightening. A doc
# can also opt out explicitly (see _numeric_checks_apply). A doc with no
# parseable `created` date is grandfathered (fail-open) so legacy/no-frontmatter
# plans and the CLI's ad-hoc validate path never break.
# --------------------------------------------------------------------------- #
NUMERIC_CHECKS_EFFECTIVE_DATE = date(2026, 7, 15)

# ADR-004 reliability floor.
MIN_SEEDS = 8

# Explicit opt-out markers (frontmatter key OR body marker line).
#
# TS-11 hardening (2026-07-16): a BARE exemption marker no longer disables the
# numeric checks. A valid exemption MUST carry both a `reason=...` and an
# `expires=YYYY-MM-DD` (an escape hatch with an owner and an expiry, not a silent
# permanent off-switch), and it stamps the plan explicitly NON-CERTIFIABLE. An
# exemption that is malformed (missing reason/expires) OR expired is refused —
# the numeric checks stay enforced and the malformed/expired exemption is itself
# reported as an issue. See `_parse_exemption`.
_NUMERIC_EXEMPT_BODY_RE = re.compile(r"(?m)^[ \t]*#[ \t]*PRE_REG_NUMERIC_EXEMPT\b(?P<rest>[^\n]*)")
_EXEMPT_REASON_RE = re.compile(
    r"""(?i)\breason\s*[=:]\s*["']?([^"'\n]+?)["']?\s*(?:\bexpires\b|$)"""
)
_EXEMPT_EXPIRES_RE = re.compile(r"(?i)\bexpires\s*[=:]\s*[\"']?(\d{4}-\d{2}-\d{2})")

# Accepts the corpus's dominant single-seed convention ("written justification",
# used by EXP-053 family / EXP-024) plus the two explicit fallback markers the
# spec names.
_SEED_JUSTIFICATION_RE = re.compile(
    r"(?i)(written\s+justification"
    r"|single-seed\s+justification\s*:"
    r"|N\s*<\s*8\s+justification\s*:)"
)

# Seed-plan declarations. Any of these forms contributes a candidate N; the max
# across the doc is the declared reliability floor.
_SEED_N_RE = re.compile(r"(?i)\bN\s*(?:=|≥|>=|>)\s*(\d+)")  # matches N=8, N≥8, N>=8
_SEED_LIST_RE = re.compile(r"(?i)\bseeds?\s*:\s*\[([^\]]*)\]")
_SEED_COUNT_RE = re.compile(r"(?i)\b(\d+)\s+seeds\b")
_SEED_RANGE_RE = re.compile(r"\s*(\d+)\s*\.\.\s*(\d+)\s*")

# FT-mix-adjacency: the doc trains a model whose eval suite may overlap its
# training mix. Lexical mirror of preflight._is_ft_model + check_dataset_overlap.
_FT_ADJACENT_RE = re.compile(
    r"(?i)(fine[- ]?tun(?:e|ed|ing)|\bSFT\b|\bDPO\b|\bQLoRA\b|\bRLHF\b"
    r"|training[- ]mix|train_mix)"
)
# Contamination-check criterion — the doc must name at least one.
_CONTAMINATION_RE = re.compile(r"(?i)(contamination|paco?st|\btwins?\b|perturbed|held[- ]?out)")

# BH-FDR / multiplicity control vocabulary.
_FDR_RE = re.compile(
    r"(?i)(benjamini|hochberg|\bBH-?FDR\b|\bFDR\b|false[- ]discovery"
    r"|multiplicity|multiple[- ]compar|bonferroni)"
)
_MAX_HYPOTHESES_WITHOUT_FDR = 10

# A significance claim: the plan asserts it will read a p-value / declare an
# effect "significant". Combined with >1 hypothesis this is a multiple-comparison
# situation and REQUIRES a declared multiplicity control (TS-11), independent of
# the >10-label heuristic.
_SIGNIF_CLAIM_RE = re.compile(
    r"(?i)(p\s*[<≤]\s*0?\.\d+|p-?value|statistical(?:ly)?\s+signif|\bsignifican(?:t|ce)\b"
    r"|reject\s+(?:the\s+)?null|\balpha\s*=\s*0?\.\d+)"
)

# Slug must match this pattern, drawn from the H1 or filename.
# First char uppercase; subsequent chars may be upper/lowercase letters, digits, _ or -.
# Lowercase tail enables suffix variants like EXP-001b, EXP-002c.
SLUG_RE = re.compile(r"^[A-Z][A-Za-z0-9_-]{2,63}$")


@dataclass(frozen=True)
class PlanValidation:
    plan_path: Path
    slug: str
    title: str
    missing_sections: list[str]
    git_sha: str | None
    git_dirty: bool
    # Pre-registration numeric checks (enforced only for docs created on/after
    # NUMERIC_CHECKS_EFFECTIVE_DATE; each issue is None when passing or N/A).
    numeric_checks_enforced: bool = False
    seed_issue: str | None = None
    contamination_issue: str | None = None
    fdr_issue: str | None = None
    # A malformed / expired exemption is a HARD issue (TS-11) — a bare marker no
    # longer disables the checks. When a VALID (reasoned, unexpired) exemption is
    # present, ``exempt_noncertifiable`` is True: the plan may be committed but is
    # explicitly flagged as unable to ground a certified/deployable claim.
    exemption_issue: str | None = None
    exempt_noncertifiable: bool = False

    @property
    def numeric_issues(self) -> list[str]:
        """Enforced numeric-check failures (empty when grandfathered/clean)."""
        issues: list[str] = []
        if self.exemption_issue:
            issues.append(self.exemption_issue)
        if self.numeric_checks_enforced:
            issues.extend(
                x for x in (self.seed_issue, self.contamination_issue, self.fdr_issue) if x
            )
        return issues

    @property
    def ok(self) -> bool:
        return (
            not self.missing_sections
            and self.git_sha is not None
            and not self.git_dirty
            and not self.numeric_issues
        )


def _section_headings(text: str) -> set[str]:
    """Lower-cased H2 headings, with anything after a trailing parenthetical/em-dash stripped.

    Tolerates variants like "## Success / failure criteria (defined before running)".
    """
    out: set[str] = set()
    for line in text.splitlines():
        if line.startswith("## "):
            head = line[3:].strip().lower()
            # strip trailing parentheticals + em-dash / en-dash subtitles
            head = re.sub(r"\s*\(.*\)\s*$", "", head)  # `(anything)` at end
            head = re.sub(r"\s+[—–-]\s.*$", "", head)  # noqa: RUF001  # em-/en-/hyphen subtitle
            out.add(head.strip())
    return out


def _frontmatter(text: str) -> dict[str, object]:
    """Parse the YAML frontmatter block (``---`` … ``---``); {} if absent/invalid."""
    import yaml

    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    try:
        data = yaml.safe_load(text[3:end])
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _created_date(fm: dict[str, object]) -> date | None:
    """Parse the frontmatter ``created`` field to a date; None if missing/bad."""
    raw = fm.get("created")
    if raw is None:
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, datetime):
        return raw.date()
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


@dataclass(frozen=True)
class _Exemption:
    """Parsed state of a numeric-check exemption.

    ``present``   — an exemption marker/key appears at all.
    ``valid``     — it carries both a reason and an unexpired ``expires`` date.
    ``issue``     — a human-readable refusal (malformed or expired); None if OK.
    """

    present: bool
    valid: bool
    issue: str | None


def _parse_exemption(fm: dict[str, object], text: str, *, today: date | None = None) -> _Exemption:
    """Parse + validate a numeric-check exemption (TS-11).

    A valid exemption must carry BOTH a ``reason`` and an ``expires`` date that
    is on/after ``today``. Supported forms:

      * frontmatter ``pre_reg_numeric_exempt: {reason: "...", expires: 2026-08-01}``
      * body marker ``# PRE_REG_NUMERIC_EXEMPT reason="..." expires=2026-08-01``

    A bare marker / bare truthy key is PRESENT but NOT VALID — it no longer
    disables the checks and yields a refusal ``issue``.
    """
    today = today or datetime.now(UTC).date()
    reason: str | None = None
    expires: date | None = None
    present = False

    fm_val = fm.get("pre_reg_numeric_exempt")
    if fm_val:
        present = True
        if isinstance(fm_val, dict):
            r = fm_val.get("reason")
            reason = str(r).strip() if r else None
            expires = _created_date({"created": fm_val.get("expires")})

    m = _NUMERIC_EXEMPT_BODY_RE.search(text)
    if m:
        present = True
        rest = m.group("rest") or ""
        rmatch = _EXEMPT_REASON_RE.search(rest)
        if rmatch and rmatch.group(1).strip():
            reason = rmatch.group(1).strip()
        ematch = _EXEMPT_EXPIRES_RE.search(rest)
        if ematch:
            try:
                expires = date.fromisoformat(ematch.group(1))
            except ValueError:
                expires = None

    if not present:
        return _Exemption(present=False, valid=False, issue=None)
    if not reason or expires is None:
        return _Exemption(
            present=True,
            valid=False,
            issue=(
                "pre-registration numeric exemption is malformed — a bare marker no "
                "longer disables the checks; it must carry both `reason=<why>` and "
                '`expires=YYYY-MM-DD` (e.g. `# PRE_REG_NUMERIC_EXEMPT reason="one-shot smoke" '
                "expires=2026-08-01`). The exempted plan is non-certifiable."
            ),
        )
    if expires < today:
        return _Exemption(
            present=True,
            valid=False,
            issue=(
                f"pre-registration numeric exemption expired on {expires.isoformat()} "
                f"(today {today.isoformat()}) — renew with a new `expires=` date and reason, "
                "or bring the plan into compliance."
            ),
        )
    return _Exemption(present=True, valid=True, issue=None)


def _numeric_checks_apply(fm: dict[str, object], text: str) -> bool:
    """Whether the pre-registration numeric checks are enforced for this doc.

    Enforced iff the doc's ``created`` date is on/after
    ``NUMERIC_CHECKS_EFFECTIVE_DATE`` AND no VALID exemption is present. A
    missing/unparseable ``created`` date grandfathers the doc (fail-open). A
    malformed/expired exemption does NOT disable the checks (see
    ``_parse_exemption``); its own refusal is surfaced separately.
    """
    if _parse_exemption(fm, text).valid:
        return False
    created = _created_date(fm)
    if created is None:
        return False
    return created >= NUMERIC_CHECKS_EFFECTIVE_DATE


def _section_body(text: str, *heading_substrs: str) -> str:
    """Concatenated body of every H2 section whose heading contains a substr.

    Heading match is case-insensitive substring against the normalized H2 text
    (parentheticals / em-dash subtitles stripped, as in ``_section_headings``).
    """
    subs = tuple(s.lower() for s in heading_substrs)
    out: list[str] = []
    collecting = False
    for line in text.splitlines():
        if line.startswith("## "):
            head = line[3:].strip().lower()
            head = re.sub(r"\s*\(.*\)\s*$", "", head)
            head = re.sub(r"\s+[—–-]\s.*$", "", head)  # noqa: RUF001  # em/en/hyphen subtitle
            head = head.strip()
            collecting = any(s in head for s in subs)
            continue
        if line.startswith("# ") and not line.startswith("## "):
            collecting = False
            continue
        if collecting:
            out.append(line)
    return "\n".join(out)


def _declared_seed_ns(text: str) -> list[int]:
    """All seed-count values the doc declares, across every supported form."""
    ns: list[int] = []
    ns.extend(int(m) for m in _SEED_N_RE.findall(text))
    ns.extend(int(m) for m in _SEED_COUNT_RE.findall(text))
    for body in _SEED_LIST_RE.findall(text):
        rng = _SEED_RANGE_RE.fullmatch(body)
        if rng:
            lo, hi = int(rng.group(1)), int(rng.group(2))
            ns.append(abs(hi - lo) + 1)
            continue
        items = [x for x in body.split(",") if x.strip()]
        if items:
            ns.append(len(items))
    return ns


def _check_seed_declaration(text: str) -> str | None:
    """(a) Require an N≥8 seed plan, or a written single-seed justification."""
    if _SEED_JUSTIFICATION_RE.search(text):
        return None
    ns = _declared_seed_ns(text)
    if not ns:
        return (
            "no seed-count declaration found — declare an N≥8 seed plan "
            "(e.g. `N=8 seeds per cell` or `seeds: [1..8]`), or add a written "
            "single-seed justification (ADR-004)"
        )
    max_n = max(ns)
    if max_n < MIN_SEEDS:
        return (
            f"declared seed count N={max_n} is below the ADR-004 N≥{MIN_SEEDS} "
            "floor and no written single-seed justification is present"
        )
    return None


def _check_contamination(fm: dict[str, object], text: str) -> str | None:
    """(b) Require a contamination-check criterion when FT-mix-adjacent.

    Mirrors ``preflight.check_dataset_overlap``: an FT model graded on a suite
    that may overlap its training mix must declare a contamination criterion
    (probe / twin / PaCoST / held-out). Detection is lexical (frontmatter tags +
    body), since the doc-level check cannot resolve model cards.
    """
    tags = fm.get("tags")
    tag_text = " ".join(str(t) for t in tags) if isinstance(tags, list) else str(tags or "")
    haystack = f"{tag_text}\n{text}"
    if not _FT_ADJACENT_RE.search(haystack):
        return None
    if _CONTAMINATION_RE.search(text):
        return None
    return (
        "doc is FT-mix-adjacent (mentions fine-tuning / SFT / DPO / training-mix) "
        "but declares no contamination-check criterion (probe / twin / PaCoST / "
        "held-out suite) — required per the ADR-009 contamination amendment"
    )


def _check_fdr(text: str) -> str | None:
    """(c) Require a BH-FDR/multiplicity control when the plan runs many comparisons.

    Two independent triggers (TS-11), either of which requires a declared
    multiplicity control unless one is already named:

      1. ``>10`` distinct hypothesis labels (the original count heuristic); or
      2. a statistical-significance CLAIM (p-value / "significant" / reject-null)
         together with ``>1`` hypothesis label — a plan that will read p-values
         across multiple hypotheses is doing multiple comparisons regardless of
         how many H-labels it happens to enumerate.
    """
    section = _section_body(text, "hypothes")
    n_hyp = len({int(m) for m in re.findall(r"\bH(\d+)\b", section)})
    if _FDR_RE.search(text):
        return None
    if n_hyp > _MAX_HYPOTHESES_WITHOUT_FDR:
        return (
            f"{n_hyp} hypotheses declared (>{_MAX_HYPOTHESES_WITHOUT_FDR}) but no "
            "multiple-comparison control named — declare BH / Benjamini-Hochberg / "
            "FDR / multiplicity handling"
        )
    if n_hyp > 1 and _SIGNIF_CLAIM_RE.search(text):
        return (
            f"plan makes a statistical-significance claim across {n_hyp} hypotheses "
            "but names no multiple-comparison control — declare BH / Benjamini-Hochberg "
            "/ FDR / Bonferroni / multiplicity handling (ADR-004)"
        )
    return None


def _h1(text: str) -> str | None:
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("# ") and not line.startswith("## "):
            return line[2:].strip()
    return None


def _slug_from_text(h1: str | None, fallback: str) -> str:
    """Extract a slug from the first H1 (assumed to start with the slug) or filename."""
    if h1:
        head = h1.split(":")[0].strip()
        if SLUG_RE.match(head):
            return head
    # Filename fallback: strip leading digits/underscore prefix and .md
    stem = Path(fallback).stem
    # Match SLUG-NNN pattern (letters + dashes + digits, not greedy-trailing-dash)
    m = re.match(r"^([A-Z][A-Z0-9_]*-\d+[a-z]?)", stem)
    if m:
        return m.group(1)
    m2 = re.match(r"^([A-Z][A-Z0-9_]+)", stem)
    if m2:
        return m2.group(1)
    return stem.upper()


def _git_state(path: Path) -> tuple[str | None, bool]:
    """(commit_sha_of_file, repo_dirty_at_path)."""
    try:
        sha = (
            subprocess.check_output(
                ["git", "log", "-n", "1", "--pretty=%H", "--", path.name],
                cwd=path.parent,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            or None
        )
        dirty = bool(
            subprocess.check_output(
                ["git", "status", "--porcelain", "--", path.name],
                cwd=path.parent,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        )
        return sha, dirty
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None, True


def validate_plan(plan_path: Path) -> PlanValidation:
    text = plan_path.read_text(encoding="utf-8")
    headings = _section_headings(text)
    missing = [s for s in REQUIRED_SECTIONS if s not in headings]
    h1 = _h1(text)
    slug = _slug_from_text(h1, plan_path.name)
    title = (h1 or slug).split(":", 1)[-1].strip() or slug
    git_sha, git_dirty = _git_state(plan_path)

    # Pre-registration numeric checks — grandfathered for docs predating the
    # effective date or carrying a VALID (reasoned, unexpired) opt-out. A
    # malformed/expired exemption is a hard issue and does NOT disable the checks
    # (see _parse_exemption / _numeric_checks_apply).
    fm = _frontmatter(text)
    exemption = _parse_exemption(fm, text)
    enforced = _numeric_checks_apply(fm, text)
    seed_issue = _check_seed_declaration(text) if enforced else None
    contamination_issue = _check_contamination(fm, text) if enforced else None
    fdr_issue = _check_fdr(text) if enforced else None

    return PlanValidation(
        plan_path=plan_path,
        slug=slug,
        title=title,
        missing_sections=missing,
        git_sha=git_sha,
        git_dirty=git_dirty,
        numeric_checks_enforced=enforced,
        seed_issue=seed_issue,
        contamination_issue=contamination_issue,
        fdr_issue=fdr_issue,
        exemption_issue=exemption.issue,
        exempt_noncertifiable=exemption.valid,
    )


_SHA_PLACEHOLDER_RE = re.compile(
    r"<commit SHA filled by `?lab exp register`? at registration time>"
)


def _fill_sha_placeholder(plan_path: Path) -> str | None:
    """If the plan doc contains the pre-registration SHA placeholder, substitute HEAD SHA.

    Returns the substituted SHA on success, None if no placeholder was found.
    Writes the file in-place and runs ``git add -N`` so the change is intent-staged.
    """
    text = plan_path.read_text(encoding="utf-8")
    if not _SHA_PLACEHOLDER_RE.search(text):
        return None
    try:
        head_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=plan_path.parent,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    new_text = _SHA_PLACEHOLDER_RE.sub(head_sha, text)
    plan_path.write_text(new_text, encoding="utf-8")
    subprocess.run(
        ["git", "add", "-N", str(plan_path)],
        cwd=plan_path.parent,
        check=False,
    )
    return head_sha


def register_plan(
    plan_path: Path,
    *,
    hypothesis: str | None = None,
    allow_dirty: bool = False,
    note: str | None = None,
    slug_override: str | None = None,
) -> PlanValidation:
    """Register an experiment plan. Raises ValueError if validation fails (unless allow_dirty).

    ``slug_override`` keys the DB row under an explicit slug instead of the one
    derived from the doc's H1/filename.  Use this when the EXP doc id (e.g.
    "EXP-016c") differs from the sweep config's ``experiment.slug`` (e.g.
    "CONSTRAINT-GATE-001-C") — the runner's ``--enforce-pre-registration`` check
    looks up the sweep slug, so the two must match.
    """
    if slug_override is not None and not SLUG_RE.match(slug_override):
        raise ValueError(
            f"--slug {slug_override!r} does not match required pattern {SLUG_RE.pattern}"
        )

    # Fill the SHA placeholder before validation so git_state picks up the right SHA.
    _fill_sha_placeholder(plan_path)

    v = validate_plan(plan_path)
    if v.missing_sections:
        raise ValueError(f"plan missing required sections: {v.missing_sections}")
    if v.git_sha is None:
        raise ValueError(f"plan not committed to git: {plan_path}")
    if v.git_dirty and not allow_dirty:
        raise ValueError(
            f"plan has uncommitted changes: {plan_path} (pass --allow-dirty to override)"
        )
    if v.numeric_issues:
        raise ValueError(
            "plan fails pre-registration numeric checks:\n  - " + "\n  - ".join(v.numeric_issues)
        )

    # The DB slug is the override when provided; the doc-derived slug otherwise.
    db_slug = slug_override if slug_override is not None else v.slug
    rel_path = str(plan_path).replace(str(get_settings().code_root) + "/", "")

    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO experiments
                (slug, title, hypothesis, status, plan_path, plan_git_sha,
                 pre_registered_at, created_at)
            VALUES (%s, %s, %s, 'planned', %s, %s, %s, NOW())
            ON CONFLICT (slug) DO UPDATE SET
                title = EXCLUDED.title,
                plan_path = EXCLUDED.plan_path,
                plan_git_sha = EXCLUDED.plan_git_sha,
                pre_registered_at = EXCLUDED.pre_registered_at,
                hypothesis = COALESCE(EXCLUDED.hypothesis, experiments.hypothesis)
            """,
            (
                db_slug,
                v.title,
                hypothesis,
                rel_path,
                v.git_sha,
                datetime.now(UTC),
            ),
        )

    # MLflow additive mirror (Phase 15.2). Best-effort: never blocks the
    # canonical Postgres write. Capture the assigned MLflow experiment id
    # back into Postgres so the analysis tier can deep-link to the UI.
    try:
        from lab.observability.mlflow_mirror import MlflowMirror

        mlflow_id = MlflowMirror().upsert_experiment(
            db_slug,
            title=v.title,
            plan_path=rel_path,
            hypothesis=hypothesis,
        )
        if mlflow_id:
            with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
                cur.execute(
                    "UPDATE experiments SET mlflow_experiment_id = %s WHERE slug = %s",
                    (mlflow_id, db_slug),
                )
    except Exception:  # noqa: S110 — belt-and-suspenders; mirror already logs
        # Mirror must never break canonical registration; the mirror itself
        # already swallows + logs, this is belt-and-suspenders.
        pass

    _ = note  # reserved for future use (e.g. retroactive registration reason)
    # Return a PlanValidation whose slug reflects what was written to the DB,
    # so callers (CLI, tests) see the effective slug rather than the doc-derived one.
    if slug_override is not None:
        return PlanValidation(
            plan_path=v.plan_path,
            slug=db_slug,
            title=v.title,
            missing_sections=v.missing_sections,
            git_sha=v.git_sha,
            git_dirty=v.git_dirty,
            numeric_checks_enforced=v.numeric_checks_enforced,
            seed_issue=v.seed_issue,
            contamination_issue=v.contamination_issue,
            fdr_issue=v.fdr_issue,
            exemption_issue=v.exemption_issue,
            exempt_noncertifiable=v.exempt_noncertifiable,
        )
    return v


def is_pre_registered(slug: str) -> bool:
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT plan_git_sha FROM experiments WHERE slug = %s",
            (slug,),
        )
        row = cur.fetchone()
    return bool(row and row[0])


# ExpRun-marker join fragment (DB-sync gap fix, migration 029). `experiment_runs`
# is LLM-eval-shaped and only fits model-x-task sweeps, so interp/diffusion/agent/NLI
# ExpRuns register in `exprun_runs` instead. A run's recorded `exp_slug` is either
# the DB slug exactly, or a `<db_slug>-<suffix>` label variant (e.g. the driver
# passes `EXP-082-METRIC-RELIABILITY` for DB row `EXP-082`). The LATERAL matches
# both — exact, or a prefix variant with no exact experiments row of its own (so
# `EXP-071-BFCL` never counts under `EXP-071`). `left(...)` avoids `_`/`%` LIKE
# wildcard pitfalls in slugs. `n_markers` folds into `n_runs`; a `done` marker
# lifts a still-`planned` experiment's displayed status to `done`.
_EXPRUN_MARKER_LATERAL = """
    LEFT JOIN LATERAL (
        SELECT count(*) AS n_markers,
               count(*) FILTER (WHERE er.status = 'done') AS n_done
        FROM exprun_runs er
        WHERE er.exp_slug = e.slug
           OR (left(er.exp_slug, length(e.slug) + 1) = e.slug || '-'
               AND NOT EXISTS (SELECT 1 FROM experiments e2 WHERE e2.slug = er.exp_slug))
    ) x ON true
"""


def list_experiments() -> list[dict[str, object]]:
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT e.slug, e.title,
                   CASE WHEN e.status = 'planned' AND x.n_done > 0
                        THEN 'done' ELSE e.status END AS status,
                   e.plan_path, e.plan_git_sha, e.pre_registered_at,
                   e.started_at, e.completed_at,
                   (SELECT COUNT(*) FROM experiment_runs
                     WHERE experiment_id = e.experiment_id) + x.n_markers AS n_runs
            FROM experiments e
            {_EXPRUN_MARKER_LATERAL}
            ORDER BY e.created_at DESC
            """,
        )
        cols = [d.name for d in cur.description] if cur.description else []
        return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


def get_experiment(slug: str) -> dict[str, object] | None:
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT e.slug, e.title, e.hypothesis,
                   CASE WHEN e.status = 'planned' AND x.n_done > 0
                        THEN 'done' ELSE e.status END AS status,
                   e.plan_path, e.plan_git_sha,
                   e.pre_registered_at, e.created_at, e.started_at, e.completed_at,
                   (SELECT COUNT(*) FROM experiment_runs
                     WHERE experiment_id = e.experiment_id) + x.n_markers AS n_runs
            FROM experiments e
            {_EXPRUN_MARKER_LATERAL}
            WHERE e.slug = %s
            """,
            (slug,),
        )
        row = cur.fetchone()
        if not row:
            return None
        cols = [d.name for d in cur.description] if cur.description else []
        return dict(zip(cols, row, strict=True))
