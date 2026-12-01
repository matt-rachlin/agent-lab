#!/usr/bin/env python3
"""Retrieval-evidence census — CF-01 (Context Fabric layers-to-shipped).

The lancedb 0.19.0 ``to_arrow()`` 10-row cap gutted the BM25/sparse half of
``hybrid_query`` for every KB with more than 10 rows. It was fixed on
2026-07-14 in commit ``0ff979002e35a76bf9cb8c56caa930eea3702bc8``.

Every finding / EXP whose *result of record* was produced before that fix,
reached ``hybrid_query`` (directly or via ``kb_query``) on a KB with >10 rows,
and depended on the fused (BM25-inclusive) hit set is **tainted**: its sparse
half may have scored against only the first 10 rows.

This script is the scripted census the CF-01 proof requires. It:

1. enumerates the pre-fix retrieval documents (findings + EXPs);
2. records ``run timestamp / KB / KB row count / fusion-path / reached
   hybrid_query? / tainted? / disposition`` for each; and
3. **verifies** that every tainted public document carries the exact
   ``DO-NOT-CITE (pre-0ff9790 retrieval path)`` marker.

Run modes:
    python analysis/retrieval_evidence_census.py            # print the ledger
    python analysis/retrieval_evidence_census.py --verify    # exit 1 if any
                                                             # tainted doc lacks
                                                             # the marker

The ledger data lives here (single source of truth) and is rendered into
``analysis/retrieval-evidence-audit-2026-07-16.md``.

# LAB_GATES: exempt=labjobs reason=sub-second doc-scan census, no compute/model load
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

FIX_COMMIT = "0ff979002e35a76bf9cb8c56caa930eea3702bc8"
FIX_DATE = "2026-07-14"
MARKER = "DO-NOT-CITE (pre-0ff9790 retrieval path)"

REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class LedgerRow:
    doc: str  # repo-relative path
    run_timestamp: str  # date of the result-of-record run
    kb: str
    kb_rows: str
    fusion_path: str
    reached_hybrid_query: bool
    tainted: bool
    disposition: str


# The census set — every completed pre-fix finding/EXP that reaches
# hybrid_query via kb_query or the retrieval sweep, plus the two documents
# whose retrieval leg did NOT produce a fused result (recorded for
# completeness with a not-tainted disposition + reason).
LEDGER: list[LedgerRow] = [
    # ---- Findings ----
    LedgerRow(
        "docs/findings/F-006-rag-hybrid-wins-locals-need-kb.md",
        "2026-05..2026-07-09 (EXP-003a/003b)",
        "bash (sealed)",
        "4,620 chunks",
        "hybrid alpha-blend + RRF (dense+BM25)",
        True,
        True,
        "DO-NOT-CITE: hybrid-vs-endpoints + alpha-tuning claims scored BM25 "
        "against <=10 of 4,620 rows. kb_query-dependence (on/off) claim is "
        "directionally robust but the magnitude is tainted. Re-run required.",
    ),
    LedgerRow(
        "docs/findings/F-007-reranker-validation-refuted.md",
        "2026-05..2026-07-09",
        "bash (sealed)",
        "4,620 chunks",
        "hybrid + cross-encoder rerank (dense+BM25 candidate set)",
        True,
        True,
        "DO-NOT-CITE: reranker was scored over a hybrid candidate set whose "
        "BM25 half saw <=10 rows; the refutation baseline is tainted. Re-run "
        "required.",
    ),
    LedgerRow(
        "docs/findings/F-035-exp-044-contextual-retrieval-ceiling.md",
        "2026-06-19 (EXP-044)",
        "lab-self",
        ">10 (full self-corpus)",
        "hybrid RRF + contextual prepend + HyDE",
        True,
        True,
        "DO-NOT-CITE: recall@10 ceiling + contextual/HyDE lifts measured over "
        "a hybrid set with a gutted BM25 half. Re-run required.",
    ),
    LedgerRow(
        "docs/findings/F-043-agent-portfolio-benchmark-no-further-archival.md",
        "2026-07-05 (EXP-065b)",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf (dense+BM25)",
        True,
        True,
        "DO-NOT-CITE (retrieval-dependent cells only): body-portfolio scores "
        "that route through kb_query used the pre-fix path. Non-retrieval "
        "capability findings in this doc are unaffected — see marker note.",
    ),
    LedgerRow(
        "docs/findings/F-050-research-assistant-l1-not-deployable-verifier-contract-holds.md",
        "2026-07-10 (EXP-053)",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf (dense+BM25), k=8",
        True,
        True,
        "DO-NOT-CITE: retrieval is load-bearing (+33.3pp on lookup); the L1 "
        "grounded-accuracy readout used the pre-fix BM25 half. Re-run required.",
    ),
    LedgerRow(
        "docs/findings/F-051-research-assistant-l2-extractor-v2-gains-not-deployable.md",
        "2026-07-10 (EXP-053c)",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf (dense+BM25), k=8",
        True,
        True,
        "DO-NOT-CITE: L2 extractor-v2 gains measured over the pre-fix "
        "retrieval path. Re-run required.",
    ),
    LedgerRow(
        "docs/findings/F-052-research-assistant-citation-trust-guard-fired-reverted.md",
        "2026-07-10 (EXP-053d)",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf (dense+BM25), k=8",
        True,
        True,
        "DO-NOT-CITE: citation-trust readout + H8 guard firing measured over "
        "the pre-fix retrieval path. Re-run required.",
    ),
    LedgerRow(
        "docs/findings/F-054-exp-020-rag-held-out-reconfirms-f006-dependence.md",
        "2026-07-08 (EXP-020)",
        "pbs-agent-rag-held-v0.1",
        ">10 (held-out suite KB)",
        "hybrid RRF (dense+BM25)",
        True,
        True,
        "DO-NOT-CITE: held-out re-confirmation of F-006 dependence used the "
        "pre-fix hybrid path; the effect-size magnitude is tainted. Re-run "
        "required (contamination probe result is independent and stands).",
    ),
    # ---- EXPs ----
    LedgerRow(
        "docs/exp/EXP-003a.md",
        "2026-05..2026-07-09",
        "bash (sealed)",
        "4,620 chunks",
        "hybrid alpha/top-k sweep (dense+BM25)",
        True,
        True,
        "DO-NOT-CITE: source run for F-006 hybrid hyperparameter claims.",
    ),
    LedgerRow(
        "docs/exp/EXP-003b.md",
        "2026-05..2026-07-09",
        "bash (sealed)",
        "4,620 chunks",
        "kb_query hybrid (dense+BM25)",
        True,
        True,
        "DO-NOT-CITE: source run for F-006 agent-success claims.",
    ),
    LedgerRow(
        "docs/exp/EXP-020-rag-held-out.md",
        "2026-07-08",
        "pbs-agent-rag-held-v0.1",
        ">10 (held-out suite KB)",
        "hybrid RRF (dense+BM25)",
        True,
        True,
        "DO-NOT-CITE: source run for F-054.",
    ),
    LedgerRow(
        "docs/exp/EXP-053-research-assistant-mvp.md",
        "2026-07-10",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf, k=8",
        True,
        True,
        "DO-NOT-CITE: source run for F-050.",
    ),
    LedgerRow(
        "docs/exp/EXP-053b-research-assistant-l2.md",
        "2026-07-10",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf, k=8",
        True,
        True,
        "DO-NOT-CITE: L2 smoke-gate run used the pre-fix retrieval path.",
    ),
    LedgerRow(
        "docs/exp/EXP-053c-research-assistant-extractor-v2.md",
        "2026-07-10",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf, k=8",
        True,
        True,
        "DO-NOT-CITE: source run for F-051.",
    ),
    LedgerRow(
        "docs/exp/EXP-053d-research-assistant-citation-trust.md",
        "2026-07-10",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf, k=8",
        True,
        True,
        "DO-NOT-CITE: source run for F-052.",
    ),
    LedgerRow(
        "docs/exp/EXP-053e-research-assistant-atomic-extraction-minicheck.md",
        "2026-07-11",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf, k=8",
        True,
        True,
        "DO-NOT-CITE: atomic-extraction run used the pre-fix retrieval path.",
    ),
    LedgerRow(
        "docs/exp/EXP-065b-kb-grounded-bodies-benchmark.md",
        "2026-07-05",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf (dense+BM25)",
        True,
        True,
        "DO-NOT-CITE: source run for F-043 retrieval-dependent cells.",
    ),
    LedgerRow(
        "docs/exp/EXP-066-weak-bodies-n8-verdict.md",
        "2026-07-05",
        "lab-self",
        ">10 (full self-corpus)",
        "kb_query rrf (research_pipeline + synthesizer cells)",
        True,
        True,
        "DO-NOT-CITE (retrieval cells only): research_pipeline + synthesizer "
        "cells routed through the pre-fix kb_query path.",
    ),
    # ---- Recorded-but-not-tainted (retrieval leg did not produce a fused result) ----
    LedgerRow(
        "docs/exp/EXP-065d-domain-specific-bodies-benchmark.md",
        "2026-07-05",
        "mathlib4",
        "n/a (leg blocked)",
        "kb_query attempted; blocked before a fused result",
        False,
        False,
        "NOT TAINTED: the Mathlib kb_query leg hit two blocking issues "
        "(embedding-model/dim mismatch) and never produced a hybrid result, "
        "so no BM25-half number entered the record. No marker required; "
        "recorded here for census completeness.",
    ),
]


def render_ledger_md() -> str:
    """Render the ledger as a Markdown table (used by the audit doc)."""
    header = (
        "| Document | Run timestamp | KB | KB rows | Fusion / path | "
        "Reached `hybrid_query`? | Tainted? | Disposition |\n"
        "|---|---|---|---|---|---|---|---|\n"
    )
    rows = []
    for r in LEDGER:
        rows.append(
            f"| `{r.doc}` | {r.run_timestamp} | {r.kb} | {r.kb_rows} | "
            f"{r.fusion_path} | {'yes' if r.reached_hybrid_query else 'no'} | "
            f"{'**yes**' if r.tainted else 'no'} | {r.disposition} |"
        )
    return header + "\n".join(rows) + "\n"


def verify_markers() -> list[str]:
    """Return a list of failure messages; empty means every tainted doc is marked."""
    failures: list[str] = []
    for r in LEDGER:
        path = REPO_ROOT / r.doc
        if not path.exists():
            failures.append(f"MISSING FILE: {r.doc}")
            continue
        text = path.read_text(encoding="utf-8")
        has_marker = MARKER in text
        if r.tainted and not has_marker:
            failures.append(f"TAINTED BUT UNMARKED: {r.doc}")
        if (not r.tainted) and has_marker:
            failures.append(f"NOT-TAINTED BUT MARKED (spurious): {r.doc}")
    return failures


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--verify",
        action="store_true",
        help="exit 1 if any tainted doc lacks the DO-NOT-CITE marker",
    )
    args = ap.parse_args()

    tainted = [r for r in LEDGER if r.tainted]
    print(f"# Retrieval-evidence census (fix {FIX_COMMIT[:7]} @ {FIX_DATE})")
    print(f"# {len(LEDGER)} documents, {len(tainted)} tainted\n")
    print(render_ledger_md())

    failures = verify_markers()
    if failures:
        print("\nMARKER VERIFICATION FAILURES:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        if args.verify:
            return 1
    else:
        print("\nAll tainted documents carry the DO-NOT-CITE marker. OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
