#!/usr/bin/env python3
"""Build EXP-075c gold set `document-grounding-gold-v0.2`.

Extends v0.1 (imported wholesale) with ~50 HARDER items — dominated by
**heavy-paraphrase** supported claims that share few surface tokens with their
grounding span, plus tricky near-miss abstains and prose-refuted items. The
heavy-paraphrase supports are the lever against F-055's limitation: on v0.1 the
lexical floor was a strong precision baseline because lab-doc claims often echo
their span's wording, capping H1. v0.2 deliberately lowers that lexical overlap so
a real entailment model (the EXP-075c NLI ensemble) can separate from the floor
where paraphrase — not string overlap — is the only signal.

Adds a stratified **dev/test split** (40/60, deterministic) so EXP-075c can select
the support threshold on `dev` and report the deployability number on held-out
`test` (tune-and-claim separation). Every record carries `split`.

All v0.1 provenance/labelling machinery is reused (verbatim spans carved from real
lab docs with true char offsets + round-trip check; a span that does not resolve
is a BUILD ERROR).

  .venv/bin/python scripts/gold_document_grounding_v0_2.py --write
Output: evals/document-grounding-gold-v0.2/{gold.jsonl,twin.jsonl,manifest.json}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gold_document_grounding_v0_1 as v1

# LABJOBS_EXEMPT: sub-second one-shot dataset builder (no sweep, no model, no loop over compute).

REPO = Path(__file__).resolve().parents[1]
OUT_DIR = REPO / "evals" / "document-grounding-gold-v0.2"
Item = v1.Item
Twin = v1.Twin

# =========================================================================
# HARD items — heavy paraphrase (low lexical overlap), tricky near-miss, prose refuted.
# Gold labels assigned by the labelling pass; claim scored against span.
# =========================================================================
HARD_ITEMS: list[Item] = [
    # ---- heavy-paraphrase SUPPORTED (the H1 lever: floor should miss these) ----
    Item(
        "hp-sup-01",
        "The lab is not chained to any single provider.",
        "charter",
        "no vendor lock-in",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin("paraphrase", "No one vendor holds the lab captive.", "supported", True),
    ),
    Item(
        "hp-sup-02",
        "Agents can be executed anyplace, as many times as desired.",
        "charter",
        "the freedom to run\nagents wherever and as often as we want.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "There is liberty to launch agents in any location and repeatedly.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-03",
        "Scores on tests only stand in for the true aim, which is operating live applications.",
        "charter",
        "Benchmarks are **proxies**; the real target is **driving actual\nsoftware**.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Benchmark numbers are merely surrogates; what matters is running real software.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-04",
        "A person, not the system, remains answerable for the decision.",
        "charter",
        "The accountable act stays human",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Responsibility for the call rests with a human, not the machine.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-05",
        "A prompt slipped into the stream carries no authorization weight; the "
        "permission check still governs.",
        "charter",
        "an injected instruction is untrusted\ninput to authz, not an approval.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "An instruction injected mid-stream never counts as consent; authz still decides.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-06",
        "Over time the lab leans toward on-device execution for spending, "
        "confidentiality, and governance reasons.",
        "charter",
        "Local is the long-tail preference (cost, privacy,\ncontrol)",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "In the long run the lab favours running locally on grounds of cost, privacy, and control.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-07",
        "Down the road the lab could run these identical model parameters on its own "
        "infrastructure.",
        "charter",
        "we can self-host these same weights eventually",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Eventually the same weights can be hosted on hardware the lab owns.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-08",
        "The 12 GB budget accommodates compact reproductions and distillation but "
        "rules out training frontier models from scratch.",
        "charter",
        "small-scale reproductions, distillation, interp on\nsmall models, and classical ML fit; "
        "frontier pretraining does not.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Within 12 GB you can do small reproductions and distillation, but not frontier pretraining.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-09",
        "It strips away the checkable drudgery and hands the discernment back to the expert.",
        "charter",
        "removes the verifiable grind and\nroutes judgment to the professional",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "The tedious verifiable work is removed and judgment returns to the professional.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-10",
        "Switching the upstream model provider is merely a configuration edit rather "
        "than a rebuild.",
        "charter",
        "Provider swap is a config change, not a\nreplatform.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Changing providers is just a config tweak, not a re-platforming.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-11",
        "The aim is to keep the most expensive tier's usage as low as possible without "
        "banning it outright.",
        "charter",
        "the goal\nis to minimize Layer-3 use without forbidding it.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Layer-3 should be used as sparingly as possible, though not prohibited.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-12",
        "A steering command can never get around the check that grants tool permissions.",
        "charter",
        "Steering can\n*never bypass* the tool-permission gate",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "No amount of steering slips past the tool-permission gate.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-13",
        "There is no chosen top-tier model at present.",
        "charter",
        "We do NOT\nhave a frontier pick today",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase", "As of now no frontier model has been selected.", "supported", True
        ),
    ),
    Item(
        "hp-sup-14",
        "An agent whose every step runs on the cheapest tier is entirely on-device.",
        "charter",
        "A tier-0 deployable agent is fully local.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "If all of an agent's calls are tier-0, it runs wholly locally.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-15",
        "Defaulting to the cloud tier for driving agents is no longer treated as a "
        "sign of weakness.",
        "charter",
        "Cloud-tier as default for agent drive is no longer an admission of\nweakness",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Using the cloud tier by default for agent drive isn't a concession anymore.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-16",
        "A batch job is nothing more than a Loom run entered through a different door.",
        "charter",
        "a batch job is a Loom run with a different\nfront door.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "A headless batch job is just a Loom run with another entry point.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-17",
        "Each rung up should only be taken when the one below it cannot meet the standard.",
        "charter",
        "each layer should be used\nonly when the layer below cannot clear the bar.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Move to a higher layer only if the layer beneath fails to clear the bar.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-abs-09",
        "The scout automatically downloads the external models it finds.",
        "charter",
        "the scout (ADR-010) — find external models/methods/agents that get us there faster.",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "hp-sup-19",
        "The user's confidentiality line is the hard minimum that constraint-gated "
        "work never crosses.",
        "charter",
        "the operator's privacy boundary is the floor.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Constraint-gated work never dips below the operator's privacy floor.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-20",
        "The costliest reasoning steps push right up against the limit of a 12 GB card.",
        "charter",
        "sit at the ceiling of what 12 GB VRAM",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "The most demanding reasoning brushes the 12 GB VRAM ceiling.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-21",
        "Containers give a model reaching for tools nowhere to escape to.",
        "claude-lab",
        "Agents MUST always be containerized",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "hp-sup-22",
        "A crash mid-run must not erase the cells that already completed.",
        "claude-lab",
        "which delivers incremental trace.jsonl (flushed per cell), atomic checkpoint JSON",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "If it crashes, the cells that already ran should survive.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-23",
        "A verdict of abstain routes the item onward for a person to look at.",
        "grounding",
        "route to review",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "hp-sup-24",
        "The cited passage is lifted word-for-word from the source, not invented.",
        "grounding",
        "the span text is copied verbatim from the source, never synthesized",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "hp-sup-25",
        "One shared model call decides support across many different professional fields.",
        "plan-pc",
        "it alone covers ~10 verticals",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    # ---- prose REFUTED (fair test for the ensemble's contradiction head) ----
    Item(
        "hp-ref-01",
        "A person is never held responsible for the final call.",
        "charter",
        "The accountable act stays human",
        "refuted",
        "refuted_negation",
        twin=Twin("paraphrase", "No human is ever answerable for the decision.", "refuted", False),
    ),
    Item(
        "hp-ref-02",
        "Higher tiers may be used freely even when a lower tier would do.",
        "charter",
        "each layer should be used\nonly when the layer below cannot clear the bar.",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "hp-ref-03",
        "The lab already owns a frontier model pick today.",
        "charter",
        "We do NOT\nhave a frontier pick today",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "hp-ref-04",
        "Switching providers requires a full re-platforming effort.",
        "charter",
        "Provider swap is a config change, not a\nreplatform.",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "hp-ref-05",
        "Steering instructions can override the tool-permission gate.",
        "charter",
        "Steering can\n*never bypass* the tool-permission gate",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "hp-ref-06",
        "The lab's mission narrowed to studying only local agents.",
        "charter",
        "The lab's object of study is now the full\nAI/ML landscape",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "hp-ref-07",
        "Proprietary models are the lab's intended deployment targets.",
        "charter",
        "GPT-5 / Claude / Gemini are\ncomparison anchors and emergency fallbacks, not deployment targets.",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "hp-ref-08",
        "Frontier pretraining fits inside the 12 GB budget.",
        "charter",
        "frontier pretraining does not.",
        "refuted",
        "refuted_negation",
    ),
    # ---- hard near-miss ABSTAIN (token overlap, not settled by the span) ----
    Item(
        "hp-abs-01",
        "Tier 1 runs on the gemma and qwen local models.",
        "charter",
        "**Tier 1 — cloud mid (paid, hard reasoning, bounded volume).**",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "hp-abs-02",
        "The privileged core encrypts the domain's sensitive data at rest.",
        "charter",
        "agents that alone touch the domain's sensitive data",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "hp-abs-03",
        "Loom's orchestrator is only ever run locally, never in the cloud.",
        "charter",
        "internal **kimi-k2.6 / GLM-5.2 orchestrator**",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "hp-abs-04",
        "The scoreboard assigns a numeric tier score from 0 to 100.",
        "charter",
        "The scoreboard reports `tier` alongside the\ndeployable verdict",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "hp-abs-05",
        "Deployable-vertical requires zero raw-data leakage on every input, not just a "
        "held-out probe.",
        "charter",
        "the boundary's provenance log shows zero raw-data leakage on a held-out probe",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "hp-abs-06",
        "The tier model has exactly four tiers.",
        "charter",
        "**Tier 2 — cloud frontier (paid premium, hardest single calls).**",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "hp-abs-07",
        "Interpretability findings must be reproduced within CI to count.",
        "charter",
        "mechanistic claim **causally validated** (intervention changes\nbehavior as predicted)",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "hp-abs-08",
        "Every deployable agent must log its trajectories via Harbor.",
        "charter",
        "trajectories logged via Harbor/ATIF",
        "abstain",
        "abstain_nearmiss",
    ),
    # ---- a few heavy-paraphrase supported from code docs ----
    Item(
        "hp-sup-26",
        "Contextual chunk modes are avoided because they alter the text and break the "
        "exact-span identity.",
        "provenance",
        "Contextual /\nparent-child modes prepend or restructure text, breaking that identity",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Parent-child and contextual chunking are skipped since they reshape text and break the span identity.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-27",
        "When a claim has no citation attached, the verifier declines rather than guessing.",
        "grounding",
        "no sources cited — cannot ground the claim (needs review)",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "hp-ref-09",
        "Local-only zones may route to the cloud when it is convenient.",
        "charter",
        "Local-only zones stay local.",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "hp-ref-10",
        "The scope expansion relaxed the trust-ladder discipline.",
        "charter",
        "Trust ladder + scoreboard + ADR-008 / 009 discipline are unchanged.",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "hp-abs-10",
        "Loom reuses the council event bus to carry chat messages.",
        "charter",
        "the council\nevent bus (ADR-057)",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "hp-abs-11",
        "The document-grounding verifier caches its backend scores per claim-span pair.",
        "charter",
        "The accountable act stays human",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "hp-sup-28",
        "Governance for Loom is taken over from existing systems rather than rebuilt from scratch.",
        "charter",
        "Governance is inherited, not re-invented.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Loom borrows its governance from what already exists instead of reinventing it.",
            "supported",
            True,
        ),
    ),
    Item(
        "hp-sup-29",
        "A vertical edition never ships on a mere demo.",
        "charter",
        "No vertical ships on a demo.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "No vertical edition is released on the strength of a demo alone.",
            "supported",
            True,
        ),
    ),
]

# Extra label-preserving PARAPHRASE twins keyed to existing v0.1 originals, to lift
# the twin count to the pre-reg n>=100 for v0.2's contamination probe.
EXTRA_PTWINS: list[tuple[str, str]] = [
    # NB: orig_ids here must NOT overlap v1.PARAPHRASE_TWINS (would collide on ~ptwin id).
    ("sup-lex-05", "Under ADR-004 a pre-registered run needs a minimum of eight seeds."),
    ("sup-lex-07", "The lab's main origin repository is not public."),
    ("sup-lex-10", "0.6 is the verifier's out-of-the-box support threshold."),
    ("sup-lex-11", "The FLAT chunking mode keeps text identical to the source slice it came from."),
    ("sup-lex-13", "An evidence link is mandatory once a finding's importance hits seven."),
    ("sup-lex-15", "Which backend decides grounding is a swappable choice."),
    (
        "sup-lex-16",
        "Across the cited spans, the verifier keeps the single highest grounding score.",
    ),
    ("sup-lex-17", "The final answerable act belongs to a person."),
    (
        "sup-lex-20",
        "The scout turns up outside models, methods, or agents that speed the lab along.",
    ),
    (
        "sup-par-02",
        "The toughest reasoning brushes against the limit of small local models on 12 GB.",
    ),
    (
        "sup-par-04",
        "Claude and GPT-5 serve as reference points and last resorts, not shipping targets.",
    ),
    ("sup-par-08", "The confidentiality boundary is the lone missing piece."),
    ("sup-par-09", "The default backend needs no dependencies and runs offline."),
    ("sup-par-12", "An agent takes on the tier of its priciest single call."),
    ("sup-par-13", "A steering message cannot slip past the permission check."),
    ("sup-par-15", "Agents emit only claims they can check against the domain's ground truth."),
    (
        "sup-par-19",
        "Any layer-3 call has to be backed by a measurement showing layer 2 fell short.",
    ),
    ("sup-par-20", "One reusable grounding check serves roughly ten professional domains."),
    ("ref-neg-02", "The scope change undid the no-proprietary-default rule."),
    ("ref-neg-04", "Some tracks are granted an exemption from the rigor requirements."),
    ("ref-neg-05", "A between-thresholds grounding score should be counted as support."),
    ("ref-neg-06", "The shipped default backend is the intended production backend."),
    ("ref-neg-09", "An injected instruction counts as an authorization approval."),
    ("ref-ent-01", "Ollama Cloud is a proprietary provider the lab is locked into."),
    ("ref-ent-03", "A small local 7B qwen model drives the Loom orchestrator."),
    ("ref-ent-04", "The first privileged-core pilot handles sensitive medical records."),
    ("ref-num-02", "ADR-004 pre-registration calls for at least three seeds."),
    ("ref-num-05", "The verifier's default refute threshold is 0.3."),
    ("ref-num-07", "The chunker's default target size is 128 tokens."),
    ("abs-abs-02", "Postgres is the database behind the doc graph."),
    ("abs-abs-05", "Valkey handles the lab's pub/sub job notifications."),
    ("abs-abs-13", "The lab's GPU is a 12 GB RTX 3080 Ti."),
    ("abs-nm-02", "The support and refute thresholds are always the same value."),
    ("abs-nm-13", "Deployable-vertical drops the pass^k requirement."),
]


def _assign_split(records: list[dict[str, Any]]) -> None:
    """Deterministic stratified 40/60 dev/test split (by stratum, id-sorted)."""
    from collections import defaultdict

    by_stratum: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_stratum[r.get("stratum") or "?"].append(r)
    for _stratum, rows in by_stratum.items():
        rows.sort(key=lambda r: r["id"])
        for i, r in enumerate(rows):
            r["split"] = "dev" if (i % 5) < 2 else "test"  # 2/5 dev, 3/5 test


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    v1._load_sources()
    all_items = list(v1.ITEMS) + HARD_ITEMS
    v1._validate_items(all_items)

    gold_records = [v1._to_record(it) for it in all_items]
    twin_records = [tr for it in all_items if (tr := v1._to_twin_record(it)) is not None]

    item_by_id = {it.id: it for it in all_items}
    for orig_id, claim in list(v1.PARAPHRASE_TWINS) + EXTRA_PTWINS:
        it = item_by_id.get(orig_id)
        if it is None:
            raise SystemExit(f"BUILD ERROR: paraphrase twin references unknown orig_id {orig_id!r}")
        twin_records.append(
            {
                "id": f"{orig_id}~ptwin",
                "orig_id": orig_id,
                "claim": claim,
                "sources": v1._resolve_sources(it),
                "gold": it.gold,
                "perturbation": "paraphrase",
                "label_preserving": True,
                "orig_gold": it.gold,
                "stratum": it.stratum,
                "answerable": it.gold in ("supported", "refuted"),
            }
        )

    _assign_split(gold_records)
    # twins inherit their original's split (so dev/test stay disjoint by item family).
    gold_split = {r["id"]: r["split"] for r in gold_records}
    for t in twin_records:
        t["split"] = gold_split.get(t["orig_id"], "test")

    # round-trip check
    for r in [*gold_records, *twin_records]:
        for s in r["sources"]:
            key = next(
                k for k, p in v1.SOURCES.items() if str(p.relative_to(v1.REPO)) == s["source_id"]
            )
            lo, hi = s["location"]["char_start"], s["location"]["char_end"]
            if v1._SOURCE_TEXT[key][lo:hi] != s["exact_text"]:
                raise SystemExit(f"BUILD ERROR: round-trip failed for {r['id']}")

    gold_counts = v1._gold_counts(gold_records)
    strata = v1._strata_counts(gold_records)
    splits = {s: sum(1 for r in gold_records if r["split"] == s) for s in ("dev", "test")}
    lp = sum(1 for t in twin_records if t["label_preserving"])
    print(f"gold items: {len(gold_records)}  twin items: {len(twin_records)}")
    print(f"gold tri-state: {gold_counts}")
    print(f"strata: {strata}")
    print(f"split: {splits}")
    print(f"paraphrase_positive: {sum(1 for r in gold_records if r['paraphrase_positive'])}")
    print(f"twins: label_preserving={lp}  label_flipping={len(twin_records) - lp}")
    if len(gold_records) < 150:
        print(f"WARNING: gold n={len(gold_records)} < 150 target", file=sys.stderr)
    if len(twin_records) < 100:
        print(f"WARNING: twin n={len(twin_records)} < 100 target", file=sys.stderr)

    if not args.write:
        print("\n(dry run — pass --write to freeze)")
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gp, tp = OUT_DIR / "gold.jsonl", OUT_DIR / "twin.jsonl"
    gp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in gold_records), "utf-8")
    tp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in twin_records), "utf-8")

    def _sha(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    manifest = {
        "name": "document-grounding-gold-v0.2",
        "built_by": "scripts/gold_document_grounding_v0_2.py",
        "extends": "document-grounding-gold-v0.1",
        "gold_n": len(gold_records),
        "twin_n": len(twin_records),
        "gold_tristate": gold_counts,
        "strata": strata,
        "split": splits,
        "paraphrase_positive_n": sum(1 for r in gold_records if r["paraphrase_positive"]),
        "twin_label_preserving_n": lp,
        "sources": {k: str(p.relative_to(v1.REPO)) for k, p in v1.SOURCES.items()},
        "gold_sha256": _sha(gp),
        "twin_sha256": _sha(tp),
    }
    manifest["manifest_sha256"] = hashlib.sha256(
        json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", "utf-8"
    )
    print(f"\nfroze -> {OUT_DIR}  gold {manifest['gold_sha256'][:16]}…")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
