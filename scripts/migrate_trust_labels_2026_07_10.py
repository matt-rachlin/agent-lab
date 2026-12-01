#!/usr/bin/env python3
# LAB_GATES: exempt=all reason=one-shot doc-metadata migration over docs/findings/*.md; sub-second, no LLM/sweep
"""One-shot: ADR-008 trust-label migration (2026-07-10 audit).

ADR-008's ladder is:

    raw -> validity_passed -> reliability_confirmed -> verification_attempted
        -> verified -> finding

and the ADR rules the top MINTABLE level is ``verification_attempted`` while
the refutation battery is unwired (packages/lab-platform/.../verifier.py still
raises NotImplementedError). This migration brings the findings registry back
in line with the ladder:

* ``trust_level: verified`` -> ``verification_attempted``  (9 findings)
* ``trust_level: unverified`` -> ``raw``  (``unverified`` is NOT a ladder rung;
  10 findings, incl. the F-011 supplement)
* prose-in-field values -> clean ladder value, prose relocated to a frontmatter
  ``trust_note:`` field (F-049, F-048)

Every migrated doc gets a body audit note, an updated ``last_updated``, and — if
it carries a ``## Promotion history`` section — a demotion entry appended there.

Idempotent: a doc that already carries the 2026-07-10 audit note is skipped.

Usage:  uv run python scripts/migrate_trust_labels_2026_07_10.py [--check]
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FINDINGS = REPO_ROOT / "docs" / "findings"

AUDIT_DATE = "2026-07-10"
AUDIT_MARKER = f"{AUDIT_DATE} trust audit"

PAREN_VERIFIED = "(ADR-008: verified unmintable until refutation battery wired)"
PAREN_UNVERIFIED = (
    "(ADR-008: 'unverified' is not a ladder rung — capped at raw pending the validity gate)"
)
PAREN_PROSE = "(ADR-008: ladder value unchanged; prose relocated to a trust_note field)"


@dataclass(frozen=True)
class Migration:
    stem: str  # filename stem under docs/findings/
    old: str  # old trust_level VALUE (as shown in the audit note)
    new: str  # new ladder value
    paren: str  # rationale clause
    prose: str | None = None  # for prose-in-field docs: text moved to trust_note


_VERIFIED = [
    "F-005-12gb-agent-v0.2-tool-use",
    "F-006-rag-hybrid-wins-locals-need-kb",
    "F-007-reranker-validation-refuted",
    "F-010-qwen3-30b-moe-re-anchored-not-promoted-H2-H4-fail",
    "F-012-agentic-tool-calling-failure-modes",
    "F-013-prompt-robustness-model-property",
    "F-015-judge-calibration",
    "F-019-bfcl-perturbed-twin-contamination",
    "F-046-council-executor-jail-write-tool-bypass",
]
_UNVERIFIED = [
    "F-001-phase1-plumbing-validated",
    "F-002-reliability-pass-caret-k",
    "F-003-12gb-agent-v0.1",
    "F-004-qwen3-reasoning-ablation",
    "F-011-bfcl-v3-external-benchmark",
    "F-014-cloud-anchor-hard-suite",
    "F-017-bfcl-toolchoice-artefact",
    "F-018-tb2-gemma4-terminus2-1800s-not-viable",
    "F-020-gemma4-12b-tier-1-deployable-constraint-suite",
    "F-011-supplement-local-arms",
]

MIGRATIONS: list[Migration] = (
    [Migration(s, "verified", "verification_attempted", PAREN_VERIFIED) for s in _VERIFIED]
    + [Migration(s, "unverified", "raw", PAREN_UNVERIFIED) for s in _UNVERIFIED]
    + [
        Migration(
            "F-049-drafter-grounding-frontier-review-gated",
            "raw (single decision run, single cloud judge — see Limitations)",
            "raw",
            PAREN_PROSE,
            prose="single decision run, single cloud judge — see Limitations",
        ),
        Migration(
            "F-048-steward-first-deployable-agent",
            "validity_passed (cloud-judge cap — see Trust below)",
            "validity_passed",
            PAREN_PROSE,
            prose="cloud-judge cap — see Trust below",
        ),
    ]
)


def _replace_first_exact_line(lines: list[str], target: str, replacement: str) -> bool:
    """Replace the first line whose stripped content == ``target``. Returns
    True if a replacement was made (preserving the newline)."""
    for i, line in enumerate(lines):
        if line.rstrip("\n") == target:
            nl = "\n" if line.endswith("\n") else ""
            lines[i] = replacement + nl
            return True
    return False


def _update_last_updated(lines: list[str]) -> bool:
    """Rewrite the frontmatter ``last_updated:`` line to the audit date."""
    for i, line in enumerate(lines):
        if line.startswith("last_updated:"):
            lines[i] = f"last_updated: '{AUDIT_DATE}'\n"
            return True
    return False


def _insert_after_frontmatter_trust_level(lines: list[str], new_line: str) -> bool:
    """Insert ``new_line`` right after the frontmatter ``trust_level:`` line
    (used to add a ``trust_note:`` sibling for the prose docs)."""
    for i, line in enumerate(lines):
        if line.startswith("trust_level:"):
            lines.insert(i + 1, new_line + "\n")
            return True
    return False


def _insert_body_audit_note(lines: list[str], note: str) -> bool:
    """Insert a blockquote audit note right after the first H1 (`# `) line."""
    for i, line in enumerate(lines):
        if line.startswith("# "):
            lines.insert(i + 1, "\n")
            lines.insert(i + 2, note + "\n")
            return True
    return False


def _append_promotion_history(lines: list[str], bullet: str) -> bool:
    """Append ``bullet`` to the end of the ``## Promotion history`` section."""
    start = None
    for i, line in enumerate(lines):
        if line.rstrip("\n") == "## Promotion history":
            start = i
            break
    if start is None:
        return False
    # Find the section end: the next `## ` header, else EOF.
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    # Insert before trailing blank lines within the section.
    insert_at = end
    while insert_at - 1 > start and lines[insert_at - 1].strip() == "":
        insert_at -= 1
    lines.insert(insert_at, bullet + "\n")
    return True


def migrate_one(path: Path, m: Migration) -> tuple[bool, str]:
    text = path.read_text(encoding="utf-8")
    if AUDIT_MARKER in text:
        return False, "already migrated (audit note present)"
    lines = text.splitlines(keepends=True)

    # 1. trust_level field: for prose docs the frontmatter value is already the
    #    clean ladder value — we instead clean the body ECHO line that carries
    #    the prose. For demotions we flip the canonical field value.
    if m.prose is not None:
        cleaned = _replace_first_exact_line(lines, f"trust_level: {m.old}", f"trust_level: {m.new}")
        if not cleaned:
            return False, f"prose echo line not found: 'trust_level: {m.old}'"
        note_added = _insert_after_frontmatter_trust_level(lines, f"trust_note: '{m.prose}'")
        if not note_added:
            return False, "frontmatter trust_level: line not found for trust_note insert"
    else:
        flipped = _replace_first_exact_line(lines, f"trust_level: {m.old}", f"trust_level: {m.new}")
        if not flipped:
            return False, f"trust_level field not found: 'trust_level: {m.old}'"

    # 2. last_updated
    _update_last_updated(lines)

    # 3. body audit note
    note = f"> **{AUDIT_MARKER}:** {m.old} → {m.new} {m.paren}"
    if not _insert_body_audit_note(lines, note):
        return False, "no H1 (`# `) heading found for audit note"

    # 4. promotion-history demotion entry (only where the section exists)
    _append_promotion_history(
        lines,
        f"- {AUDIT_DATE}: {m.old} -> {m.new} — trust audit; {m.paren}",
    )

    path.write_text("".join(lines), encoding="utf-8")
    return True, f"{m.old} -> {m.new}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="dry-run; report, no writes")
    args = ap.parse_args(argv)

    changed = 0
    failed = 0
    for m in MIGRATIONS:
        path = FINDINGS / f"{m.stem}.md"
        if not path.exists():
            print(f"MISSING  {m.stem}.md")
            failed += 1
            continue
        if args.check:
            text = path.read_text(encoding="utf-8")
            status = "already" if AUDIT_MARKER in text else "would migrate"
            print(f"{status:14} {m.stem}: {m.old} -> {m.new}")
            continue
        ok, msg = migrate_one(path, m)
        if ok:
            changed += 1
            print(f"migrated  {m.stem}: {msg}")
        elif msg.startswith("already"):
            print(f"skipped   {m.stem}: {msg}")
        else:
            failed += 1
            print(f"FAILED    {m.stem}: {msg}")

    print(f"\n{changed} migrated, {failed} failed, {len(MIGRATIONS)} total")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
