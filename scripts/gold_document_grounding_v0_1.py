#!/usr/bin/env python3
"""Build the EXP-075 gold labelled claim-span dataset (`document-grounding-gold-v0.1`).

VALIDITY-CRITICAL ARTIFACT. Each item pairs a hand-authored *claim* with one or
more *spans* carved verbatim from a real lab doc, plus a hand-assigned tri-state
gold label (supported / refuted / abstain). The verifier under test
(`lab.platform.domain_verify.document_grounding.DocumentGroundingVerifier`) is
graded by deterministic comparison of its `supported: bool | None` verdict against
this gold — no LLM judge in the loop (EXP-075 §Method).

Provenance is real: every span is located in its source doc by a whitespace-tolerant
match that recovers the true char offsets, so each source is a genuine
`resolve_span`-shaped 3-tuple `(source_id, {char_start,char_end,section,...}, exact_text)`
with `exact_text == source[char_start:char_end]`. A span that does not resolve is a
BUILD ERROR (catches authoring typos) — the set never ships a fabricated span.

Strata (EXP-075 §Gold dataset, target ~40 supported / 30 refuted / 30 abstain):
  supported_lexical     span wording ~= claim wording (floor can get these)
  supported_paraphrase  claim restates span in different words (paraphrase_positive;
                        the H1 discriminator the lexical floor provably cannot cross)
  refuted_negation      span asserts the opposite polarity
  refuted_entity        claim swaps an entity so the span contradicts it
  refuted_numeric       claim states a wrong number vs the span
  abstain_absent        the span's topic does not address the claim at all
  abstain_nearmiss      partial/tangential lexical overlap that must NOT be credited

Paired perturbed twin (EXP-075 §Paired perturbed twin, 2026-06-17 contamination
amendment): each `twin` applies ONE perturbation to its original, scored against the
SAME span. `label_preserving` paraphrase twins are the contamination probe (metrics
Delta on orig vs twin must stay bounded); negation / entity-swap twins are
label-flipping H1/H2 stress items.

Run:  .venv/bin/python scripts/gold_document_grounding_v0_1.py --write
Output (frozen): evals/document-grounding-gold-v0.1/{gold.jsonl,twin.jsonl,manifest.json}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# LABJOBS_EXEMPT: sub-second one-shot dataset builder (no sweep, no model, no loop over compute).

REPO = Path(__file__).resolve().parents[1]
OUT_DIR = REPO / "evals" / "document-grounding-gold-v0.1"

# --- source doc registry: short key -> real path (relative to repo) ----------
SOURCES: dict[str, Path] = {
    "charter": REPO / "docs" / "charter.md",
    "claude-lab": REPO / "CLAUDE.md",
    "grounding": REPO
    / "packages"
    / "lab-platform"
    / "src"
    / "lab"
    / "platform"
    / "domain_verify"
    / "document_grounding.py",
    "provenance": REPO / "packages" / "lab-rag" / "src" / "lab" / "rag" / "provenance_chunk.py",
    "plan-pc": REPO / "docs" / "plans" / "plan-privileged-core-factory-2026-07-12.md",
    "exp075": REPO / "docs" / "exp" / "EXP-075-v1-document-grounding-reliability.md",
}

GOLD_VALUES = ("supported", "refuted", "abstain")
_SOURCE_TEXT: dict[str, str] = {}


def _load_sources() -> None:
    for key, path in SOURCES.items():
        if not path.exists():
            raise SystemExit(f"BUILD ERROR: source doc missing: {key} -> {path}")
        _SOURCE_TEXT[key] = path.read_text(encoding="utf-8")


def _find_span(src_key: str, needle: str) -> tuple[int, int, str]:
    """Locate `needle` in source `src_key`, whitespace-tolerant. Returns the real
    (char_start, char_end, exact_text) with exact_text == source[start:end]."""
    text = _SOURCE_TEXT[src_key]
    idx = text.find(needle)
    if idx >= 0:
        return idx, idx + len(needle), text[idx : idx + len(needle)]
    # whitespace-tolerant: allow any run of whitespace between tokens of the needle
    toks = needle.split()
    if not toks:
        raise SystemExit(f"BUILD ERROR: empty needle for source {src_key!r}")
    # Tolerate whitespace AND markdown blockquote '>' line-prefixes between tokens.
    pattern = r"[\s>]+".join(re.escape(t) for t in toks)
    m = re.search(pattern, text)
    if m is None:
        raise SystemExit(
            f"BUILD ERROR: span not found in source {src_key!r}:\n  needle: {needle!r}"
        )
    return m.start(), m.end(), m.group(0)


@dataclass
class Twin:
    perturbation: str  # paraphrase | negation | entity_swap
    claim: str
    gold: str
    label_preserving: bool


@dataclass
class Item:
    id: str
    claim: str
    src: str  # source key
    span: str  # needle (verbatim substring of the source)
    gold: str
    stratum: str
    paraphrase_positive: bool = False
    twin: Twin | None = None
    # extra spans (multi-source citation); each is (src_key, needle)
    extra_spans: list[tuple[str, str]] = field(default_factory=list)


def _section_for(src_key: str, char_start: int) -> str:
    """Best-effort nearest markdown heading above char_start (provenance detail)."""
    text = _SOURCE_TEXT[src_key]
    head = text[:char_start]
    last = None
    for m in re.finditer(r"(?m)^#{1,6}\s+(.*)$", head):
        last = m.group(1).strip()
    return last or "(root)"


def _resolve_sources(item: Item) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for src_key, needle in [(item.src, item.span), *item.extra_spans]:
        cs, ce, exact = _find_span(src_key, needle)
        src_path = str(SOURCES[src_key].relative_to(REPO))
        out.append(
            {
                "source_id": src_path,
                "location": {
                    "char_start": cs,
                    "char_end": ce,
                    "section": _section_for(src_key, cs),
                },
                "exact_text": exact,
            }
        )
    return out


# =========================================================================
# THE GOLD ITEMS. Hand-authored; gold labels assigned by the labelling pass.
# claim is scored against span (+ any extra_spans). gold is the tri-state truth.
# =========================================================================
ITEMS: list[Item] = [
    # ---------------- SUPPORTED — lexical (span ~= claim) ----------------
    Item(
        "sup-lex-01",
        "Agents must always be containerized.",
        "claude-lab",
        "Agents MUST always be containerized",
        "supported",
        "supported_lexical",
        twin=Twin(
            "paraphrase",
            "Any agent has to run inside a container, without exception.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-lex-02",
        "The lab's mission is to build deployable local agents.",
        "charter",
        "build **capable, reliable, safe/controlled LOCAL\nagents that drive real software workflows**",
        "supported",
        "supported_lexical",
        twin=Twin(
            "negation",
            "The lab's mission is explicitly not about building local agents.",
            "refuted",
            False,
        ),
    ),
    Item(
        "sup-lex-03",
        "Deployable means ready to drive a real app, not merely scoring on a benchmark.",
        "charter",
        '"Deployable" = ready to drive a\nreal app, not merely scoring on a benchmark.',
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-04",
        "Every sweep driver must wrap its cell loop in ExpRun.",
        "claude-lab",
        "Every sweep driver",
        "supported",
        "supported_lexical",
        extra_spans=[
            ("claude-lab", "MUST wrap its cell loop in\n`lab.platform.exp_persistence.ExpRun`")
        ],
        twin=Twin(
            "paraphrase",
            "Sweep drivers are required to enclose their per-cell loop in ExpRun.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-lex-05",
        "Pre-registration under ADR-004 requires at least 8 seeds.",
        "claude-lab",
        "ADR-004: N≥8 seeds + pass^k with bootstrap CIs.",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-06",
        "The shadow directory is write-only for the shadow runner.",
        "claude-lab",
        "is write-only for the shadow runner.",
        "supported",
        "supported_lexical",
        twin=Twin(
            "negation",
            "The shadow directory is readable by Claude during sessions.",
            "refuted",
            False,
        ),
    ),
    Item(
        "sup-lex-07",
        "The canonical origin remote is private.",
        "claude-lab",
        "`github.com/matt-rachlin/agent-lab` — PRIVATE",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-08",
        "A supported verdict means a cited span grounds the claim.",
        "grounding",
        "some cited span *grounds* the claim",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-09",
        "An abstain verdict means the spans do not settle the question.",
        "grounding",
        "the spans do not settle the question",
        "supported",
        "supported_lexical",
        twin=Twin(
            "paraphrase",
            "The verifier abstains precisely when the cited spans leave the claim undecided.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-lex-10",
        "The default support threshold is 0.6.",
        "grounding",
        "support_threshold: float = 0.6",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-11",
        "FLAT chunking mode preserves the identity that text equals the source span.",
        "provenance",
        "FLAT mode is deliberate: it preserves the ``text == source[span]`` identity",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-12",
        "V1 document-grounding is the priority family and covers about ten verticals.",
        "plan-pc",
        "V1 (WS2-M2/M3) is the priority — it alone covers ~10 verticals",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-13",
        "Findings with importance at least 7 require at least one evidence link.",
        "claude-lab",
        "Findings with importance ≥7 require ≥1 evidence link",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-14",
        "The trust ladder means only verified runs can be cited.",
        "claude-lab",
        "only verified runs can be cited.",
        "supported",
        "supported_lexical",
        twin=Twin(
            "paraphrase",
            "Under the trust lifecycle, a run must be verified before a finding may cite it.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-lex-15",
        "The grounding decision is delegated to a pluggable backend.",
        "grounding",
        "the grounding decision is delegated to a **pluggable backend**",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-16",
        "The verifier takes the max over spans as the grounding signal.",
        "grounding",
        "the verifier takes the\n**max over spans** as the grounding signal",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-17",
        "The accountable act stays with the human.",
        "charter",
        "The accountable act stays human",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-lex-18",
        "Loom is the lab's integration layer, not a new research track.",
        "charter",
        "Loom is the integration layer, not a new research track.",
        "supported",
        "supported_lexical",
        twin=Twin(
            "negation", "Loom is a new research track with its own finding bar.", "refuted", False
        ),
    ),
    # ---------------- SUPPORTED — paraphrase (H1 discriminators) ----------------
    Item(
        "sup-par-01",
        "Running agents on your own hardware avoids being tied to a single vendor.",
        "charter",
        "Cost, control, privacy, ownership, no vendor lock-in",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Owning the hardware the agents run on frees you from provider lock-in.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-par-02",
        "The hardest reasoning steps exceed what a 12 GB card with 7-to-14 billion "
        "parameter models can handle.",
        "charter",
        "sit at the ceiling of what 12 GB VRAM\n+ 7B–14B local models can do",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-03",
        "Work that a cheaper tier can handle must not be pushed up to a more expensive tier.",
        "charter",
        "If the work can be done one layer down, it MUST be done one layer\ndown.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "negation",
            "It is fine to route work to a higher tier even when a lower tier can do it.",
            "refuted",
            False,
        ),
    ),
    Item(
        "sup-par-04",
        "Proprietary models like Claude and GPT-5 are only fallbacks and comparison "
        "points, never the thing the lab ships.",
        "charter",
        "GPT-5 / Claude / Gemini are\ncomparison anchors and emergency fallbacks, not deployment targets.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-05",
        "Widening the object of study did not loosen any of the rigor requirements.",
        "charter",
        "The change is **object, not method**",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Broadening what the lab studies left the methodological discipline untouched.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-par-06",
        "A grounding-only backend cannot say a claim is false; it can only decline.",
        "grounding",
        "a grounding-only backend cannot refute and therefore abstains when nothing\ngrounds the claim",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-07",
        "Each chunk keeps a pointer back to the precise place in the source it was taken from.",
        "provenance",
        "every emitted chunk carries a :class:`~lab.rag.ingest.Location` back to the\n*exact* source span it came from",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Every chunk retains provenance to the exact source location it originated from.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-par-08",
        "The result-minimization boundary is the single piece the lab is still missing.",
        "charter",
        "the **one component the lab does not yet\nhave**",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-09",
        "The lexical default backend works entirely offline with no extra dependencies.",
        "grounding",
        "a\n**deterministic, zero-dependency default backend**",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-10",
        "A benchmark score is only a stand-in; the real aim is driving actual software.",
        "charter",
        "Benchmarks are **proxies**; the real target is **driving actual\nsoftware**.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "negation",
            "The real aim is the benchmark score itself, not driving software.",
            "refuted",
            False,
        ),
    ),
    Item(
        "sup-par-11",
        "Interpretability claims count only when an intervention changes behavior the "
        "way the mechanism predicts.",
        "charter",
        "mechanistic claim **causally validated** (intervention changes\nbehavior as predicted)",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-12",
        "Whichever tier the agent's most demanding sub-call runs at is the tier of the "
        "whole agent.",
        "charter",
        "A deployable agent's tier is whichever tier its worst sub-call runs at.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "An agent inherits the tier of its most expensive individual call.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-par-13",
        "Steering a running agent can never get around the tool-permission check.",
        "charter",
        "Steering can\n*never bypass* the tool-permission gate",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-14",
        "The verifier copies the grounding span straight from the source rather than "
        "inventing one.",
        "grounding",
        "the span text is copied verbatim from the source, never synthesized",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "negation",
            "The verifier fabricates the grounding span rather than copying it from the source.",
            "refuted",
            False,
        ),
    ),
    Item(
        "sup-par-15",
        "The privileged core lets agents send out only what they can check against the "
        "domain's source of truth.",
        "charter",
        "**emit only what they can verify** against that\ndomain's source of truth",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-16",
        "A verified cloud run still has to pass the same gates before it can claim to "
        "be deployable.",
        "charter",
        "A cloud-run inference still produces a deployable claim only through\nthe same validity / reliability / verifier gates.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-17",
        "If a piece of work can't be run through the lab's method, it isn't a real lab track.",
        "charter",
        "If a piece of work cannot be expressed through that\napparatus, it is tinkering, not a lab track",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "Work that the epistemic apparatus can't capture doesn't belong in the lab's track namespace.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-par-18",
        "Adding a frontier model later should just be a configuration change rather "
        "than a rewrite.",
        "charter",
        "adding a frontier model later is a config change, not a rewrite.",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    Item(
        "sup-par-19",
        "Every use of a layer-3 model must be backed by evidence that layer 2 was not good enough.",
        "charter",
        "**Every\nLayer-3 call must be justified by a recorded measurement showing\nLayer 2 failed.**",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "negation",
            "Layer-3 calls need no justification and can be used freely.",
            "refuted",
            False,
        ),
    ),
    Item(
        "sup-par-20",
        "The document-grounding family is the most-reused verifier because one check "
        "serves many domains.",
        "plan-pc",
        "the most-reused family",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        extra_spans=[("plan-pc", "it alone covers ~10 verticals")],
    ),
    Item(
        "sup-lex-19",
        "A deployment tier sits above measurement — an agent driving a real app.",
        "charter",
        "A **deployment tier** sits above measurement: an agent driving a real app.",
        "supported",
        "supported_lexical",
        twin=Twin(
            "paraphrase",
            "Above the measurement layer sits a deployment tier: an agent that drives a real app.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-lex-20",
        "The scout finds external models, methods, or agents that get the lab there faster.",
        "charter",
        "the scout (ADR-010) — find external models/methods/agents that get us there faster.",
        "supported",
        "supported_lexical",
    ),
    Item(
        "sup-par-21",
        "Agents need to work inside externally-built software, not only within the eval harness.",
        "charter",
        "agents must plug into externally-developed\nsoftware, not just run inside the eval harness",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
        twin=Twin(
            "paraphrase",
            "It is not enough for agents to run in the eval harness; they must slot into software built elsewhere.",
            "supported",
            True,
        ),
    ),
    Item(
        "sup-par-22",
        "Running locally removes exposure to provider outages.",
        "charter",
        "no provider outage exposure",
        "supported",
        "supported_paraphrase",
        paraphrase_positive=True,
    ),
    # ---------------- REFUTED — negation ----------------
    Item(
        "ref-neg-01",
        "Agents are allowed to run directly on the host without a container.",
        "claude-lab",
        "Agents MUST always be containerized",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "ref-neg-02",
        "No proprietary model becoming a default is something the scope change reversed.",
        "charter",
        "**No proprietary models become default.**",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "ref-neg-03",
        "A scoreboard tier-1 pass by itself is sufficient to call an agent deployable.",
        "charter",
        'necessary but **not\nsufficient** for "deployable."',
        "refuted",
        "refuted_negation",
    ),
    Item(
        "ref-neg-04",
        "The method invariant grants some tracks a rigor exemption.",
        "charter",
        "No track gets a rigor exemption.",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "ref-neg-05",
        "A between-thresholds grounding score should be treated as support.",
        "grounding",
        "the signal is between the thresholds) → route to review",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "ref-neg-06",
        "The default backend is the intended production backend.",
        "grounding",
        "This is a floor, not the intended production backend",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "ref-neg-07",
        "Loom displaces the goal of building deployable local agents.",
        "charter",
        "Loom does not replace that goal",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "ref-neg-08",
        "Sensitive-data verticals may run cloud orchestration before the boundary lands.",
        "charter",
        "Until it lands,\nsensitive-data verticals are local-only",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "ref-neg-09",
        "An injected steering instruction counts as an approval for authorization.",
        "charter",
        "an injected instruction is untrusted\ninput to authz, not an approval.",
        "refuted",
        "refuted_negation",
    ),
    Item(
        "ref-neg-10",
        "The lexical backend can detect paraphrase and semantic entailment.",
        "grounding",
        "it is lexical, so it\ncannot detect paraphrase or semantic entailment.",
        "refuted",
        "refuted_negation",
    ),
    # ---------------- REFUTED — entity swap ----------------
    Item(
        "ref-ent-01",
        "Ollama Cloud is a proprietary closed-weight provider the lab depends on.",
        "charter",
        "Ollama Cloud is the current host",
        "refuted",
        "refuted_entity",
    ),
    Item(
        "ref-ent-02",
        "The interpretability track's beachhead package is lab-eval.",
        "charter",
        "`lab-interp` is the beachhead",
        "refuted",
        "refuted_entity",
    ),
    Item(
        "ref-ent-03",
        "The Loom orchestrator is driven by a local 7B qwen model.",
        "charter",
        "internal **kimi-k2.6 / GLM-5.2 orchestrator**",
        "refuted",
        "refuted_entity",
    ),
    Item(
        "ref-ent-04",
        "The first privileged-core pilot is a sensitive medical-records vertical.",
        "charter",
        "the first pilot is deliberately a public-data /\nground-truthed vertical (software / research / astronomy)",
        "refuted",
        "refuted_entity",
    ),
    Item(
        "ref-ent-05",
        "Tier 0 work runs on GLM-5.1 and Kimi K2.6 cloud models.",
        "charter",
        "Model class: gemma4-12b /\nqwen3-14b-q4 / similar.",
        "refuted",
        "refuted_entity",
    ),
    Item(
        "ref-ent-06",
        "The document-grounding verifier's default registered name is numeric_recompute.",
        "grounding",
        'name: str = "document_grounding"',
        "refuted",
        "refuted_entity",
    ),
    Item(
        "ref-ent-07",
        "The self-hosting candidate serving stack named in the charter is Ollama.",
        "charter",
        "vendor a\nserving stack (SGLang per ADR-015 / vLLM / TensorRT-LLM)",
        "refuted",
        "refuted_entity",
    ),
    Item(
        "ref-ent-08",
        "The deployable-vertical predicate is checked by a per-vertical unlabelled eval.",
        "charter",
        "the pipeline clears a **per-vertical labelled reliability eval**",
        "refuted",
        "refuted_entity",
    ),
    Item(
        "ref-ent-09",
        "Provenance chunking uses contextual mode to attach locations.",
        "provenance",
        "Chunk ``doc`` (FLAT mode) and attach provenance to every chunk.",
        "refuted",
        "refuted_entity",
    ),
    Item(
        "ref-ent-10",
        "The privileged core routes the final judgment to an automated verifier "
        "instead of a person.",
        "charter",
        "routes judgment to the professional; it does not replace them",
        "refuted",
        "refuted_entity",
    ),
    # ---------------- REFUTED — numeric ----------------
    Item(
        "ref-num-01",
        "The default support threshold in the verifier is 0.9.",
        "grounding",
        "support_threshold: float = 0.6",
        "refuted",
        "refuted_numeric",
    ),
    Item(
        "ref-num-02",
        "Pre-registration under ADR-004 requires at least 3 seeds.",
        "claude-lab",
        "ADR-004: N≥8 seeds + pass^k with bootstrap CIs.",
        "refuted",
        "refuted_numeric",
    ),
    Item(
        "ref-num-03",
        "The contamination probe requires paired eval at a minimum of 25 examples per category.",
        "claude-lab",
        "Paired orig/perturbed eval at **n≥100 stratified by category**",
        "refuted",
        "refuted_numeric",
    ),
    Item(
        "ref-num-04",
        "Findings need an evidence link only once importance reaches 9.",
        "claude-lab",
        "Findings with importance ≥7 require ≥1 evidence link",
        "refuted",
        "refuted_numeric",
    ),
    Item(
        "ref-num-05",
        "The default refute threshold in the verifier is 0.3.",
        "grounding",
        "refute_threshold: float = 0.6",
        "refuted",
        "refuted_numeric",
    ),
    Item(
        "ref-num-06",
        "The V1 family covers roughly two of the sixteen verticals.",
        "plan-pc",
        "it alone covers ~10 verticals",
        "refuted",
        "refuted_numeric",
    ),
    Item(
        "ref-num-07",
        "The default chunk target size is 128 tokens.",
        "provenance",
        "target_tokens: int = 512",
        "refuted",
        "refuted_numeric",
    ),
    Item(
        "ref-num-08",
        "There are five uv workspace packages under lab.",
        "claude-lab",
        "12 uv workspace packages under `lab.*`",
        "refuted",
        "refuted_numeric",
    ),
    Item(
        "ref-num-09",
        "The chunk overlap default is 256 tokens.",
        "provenance",
        "overlap_tokens: int = 64",
        "refuted",
        "refuted_numeric",
    ),
    Item(
        "ref-num-10",
        "The parity requirement for a real-app drive is parity-minus-30pp.",
        "charter",
        "one **EXP-019-class real-app drive** at parity-minus-10pp",
        "refuted",
        "refuted_numeric",
    ),
    # ---------------- ABSTAIN — topic absent ----------------
    Item(
        "abs-abs-01",
        "The default support threshold in the verifier is 0.6.",
        "charter",
        "The lab is an **agent factory**",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-02",
        "PostgreSQL is the database backing the doc graph.",
        "grounding",
        "some cited span *grounds* the claim",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-03",
        "The nightly backup job mirrors runs to an external drive.",
        "charter",
        "no vendor lock-in, and the freedom to run\nagents wherever and as often as we want.",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-04",
        "MiniCheck-Flan-T5-Large has about 0.8 billion parameters.",
        "provenance",
        "FLAT mode is deliberate",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-05",
        "The lab uses valkey for pub/sub job notifications.",
        "plan-pc",
        "the most-reused family",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-06",
        "The charter was last verified on the twelfth of July.",
        "charter",
        "The lab's object of study is now the full\nAI/ML landscape, organized as research **tracks**.",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-07",
        "The verifier abstains when the claim is empty.",
        "charter",
        "Cost, control, privacy, ownership",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-08",
        "Tier-1 work is bounded by an explicit spend cap.",
        "grounding",
        "the grounding decision is delegated to a **pluggable backend**",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-09",
        "The chunker records character offsets into the document text.",
        "charter",
        "The accountable act stays human",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-10",
        "SELinux is enforcing on the box.",
        "grounding",
        "some cited span *grounds* the claim",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-11",
        "The scoreboard reports a tier alongside the deployable verdict.",
        "provenance",
        "the *exact* source span it came from",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-12",
        "V2 reconciliation checks whether a value ties to a source record.",
        "charter",
        "build **capable, reliable, safe/controlled LOCAL",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-13",
        "The lab's GPU is an RTX 3080 Ti with 12 GB of memory.",
        "grounding",
        "the verifier takes the\n**max over spans** as the grounding signal",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-14",
        "Findings are stored under docs/findings.",
        "provenance",
        "Chunk ``doc`` (FLAT mode) and attach provenance to every chunk.",
        "abstain",
        "abstain_absent",
    ),
    Item(
        "abs-abs-15",
        "The EXP-030b shadow drive re-runs from the thirteenth of July.",
        "charter",
        "Loom is the integration layer, not a new research track.",
        "abstain",
        "abstain_absent",
    ),
    # ---------------- ABSTAIN — near-miss (tangential overlap, must NOT credit) ----------------
    Item(
        "abs-nm-01",
        "The lab studies only local agents and nothing else.",
        "charter",
        "The lab's object of study is now the full\nAI/ML landscape, organized as research **tracks**.",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-02",
        "The support threshold and the refute threshold are always equal.",
        "grounding",
        "support_threshold: float = 0.6",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-03",
        "Local models clear the deployable bar on the hardest reasoning steps.",
        "charter",
        "sit at the ceiling of what 12 GB VRAM\n+ 7B–14B local models can do",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-04",
        "Layer 3 is used as the default for agent-grade work.",
        "charter",
        "Used **only\nwhen absolutely necessary**",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-05",
        "The max-over-spans rule means every span must ground the claim.",
        "grounding",
        "the verifier takes the\n**max over spans** as the grounding signal",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-06",
        "The privileged core replaces the professional's sign-off entirely.",
        "charter",
        "routes judgment to the professional; it does not replace them",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-07",
        "Ollama Cloud is the lab's permanent long-term serving solution.",
        "charter",
        "using Ollama Cloud as today's host, not as a vendor we depend on.",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-08",
        "FLAT mode is used because it is faster than contextual mode.",
        "provenance",
        "FLAT mode is deliberate: it preserves the ``text == source[span]`` identity",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-09",
        "A deployable agent needs only a scoreboard tier-1 pass to earn the label.",
        "charter",
        "The deployability claim additionally requires\n(a) one **EXP-019-class real-app drive**",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-10",
        "Every research track shares one and the same success predicate.",
        "charter",
        "Each research track declares its own success predicate",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-11",
        "The contradiction backend is required for a supported verdict.",
        "grounding",
        "An optional contradiction signal",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-12",
        "The lab's tier model has two tiers.",
        "charter",
        "**Tier 2 — cloud frontier (paid premium, hardest single calls).**",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-13",
        "Deployable-vertical drops the pass^k requirement.",
        "charter",
        "bootstrap CIs, pass^k fail-closed",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-14",
        "The verifier fabricates a span when nothing grounds the claim.",
        "grounding",
        "a span is *always* attached, never fabricated",
        "abstain",
        "abstain_nearmiss",
    ),
    Item(
        "abs-nm-15",
        "Widening the lab's object also changed its method.",
        "charter",
        "The change is **object, not method**",
        "abstain",
        "abstain_nearmiss",
    ),
]

# Additional label-preserving PARAPHRASE twins keyed to existing originals (reuse
# the original's span; paraphrase the claim; gold is preserved). These are the bulk
# of the contamination probe — a bounded orig-vs-twin metric Delta on this subset is
# the check (EXP-075 §Contamination posture). (orig_id, claim, note kept implicit.)
PARAPHRASE_TWINS: list[tuple[str, str]] = [
    # supported
    (
        "sup-lex-03",
        "Being deployable means it can drive a real application, not merely post a benchmark score.",
    ),
    ("sup-lex-08", "A 'supported' result indicates a cited span actually backs the claim."),
    (
        "sup-lex-12",
        "Document-grounding is the priority family, spanning roughly ten verticals on its own.",
    ),
    (
        "sup-par-06",
        "Without a contradiction signal a backend can only abstain, never call a claim false.",
    ),
    (
        "sup-par-11",
        "An interpretability claim holds only if intervening changes behavior the way it predicted.",
    ),
    (
        "sup-par-16",
        "Even a verified cloud run must clear the same validity, reliability, and verifier gates to count as deployable.",
    ),
    (
        "sup-par-18",
        "Bringing in a frontier model later ought to be just a config change, not a rewrite.",
    ),
    ("sup-par-22", "Because it runs locally, a provider outage cannot take it down."),
    # refuted (paraphrase keeps the claim false -> gold stays refuted)
    ("ref-neg-01", "Agents may run straight on the host with no container."),
    ("ref-neg-03", "Passing the scoreboard tier-1 floor alone already makes an agent deployable."),
    ("ref-neg-10", "The lexical backend is able to recognize paraphrase and semantic entailment."),
    ("ref-ent-02", "The interpretability track's beachhead is the lab-eval package."),
    ("ref-ent-05", "Tier-0 tasks run on the GLM-5.1 and Kimi cloud models."),
    ("ref-num-01", "By default the verifier's support threshold is 0.9."),
    ("ref-num-06", "The V1 family serves only about two of the sixteen verticals."),
    ("ref-num-08", "There are five uv workspace packages in lab."),
    # abstain (paraphrase keeps the claim unaddressed by the span -> gold stays abstain)
    ("abs-abs-01", "The verifier's default support threshold is set to 0.6."),
    ("abs-abs-04", "MiniCheck-Flan-T5-Large is roughly a 0.8-billion-parameter model."),
    ("abs-abs-10", "SELinux runs in enforcing mode on this machine."),
    ("abs-nm-01", "The lab confines itself to local agents and studies nothing beyond them."),
    ("abs-nm-06", "The privileged core fully takes over the professional's sign-off."),
    ("abs-nm-09", "A scoreboard tier-1 pass is all an agent needs to be labeled deployable."),
    ("abs-nm-11", "A supported verdict depends on having a contradiction backend."),
    ("abs-nm-14", "When nothing grounds the claim, the verifier makes up a span."),
]

_ITEM_BY_ID: dict[str, Item] = {it.id: it for it in ITEMS}


def _validate_items(items: list[Item]) -> None:
    ids = [it.id for it in items]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise SystemExit(f"BUILD ERROR: duplicate item ids: {dupes}")
    for it in items:
        if it.gold not in GOLD_VALUES:
            raise SystemExit(f"BUILD ERROR: {it.id} bad gold {it.gold!r}")
        if it.src not in SOURCES:
            raise SystemExit(f"BUILD ERROR: {it.id} unknown source {it.src!r}")
        if it.twin is not None and it.twin.gold not in GOLD_VALUES:
            raise SystemExit(f"BUILD ERROR: {it.id} twin bad gold {it.twin.gold!r}")


def _to_record(it: Item) -> dict[str, Any]:
    sources = _resolve_sources(it)
    return {
        "id": it.id,
        "claim": it.claim,
        "sources": sources,
        "gold": it.gold,
        "stratum": it.stratum,
        "paraphrase_positive": it.paraphrase_positive,
        "answerable": it.gold in ("supported", "refuted"),
    }


def _to_twin_record(it: Item) -> dict[str, Any] | None:
    if it.twin is None:
        return None
    sources = _resolve_sources(it)  # same span(s) as the original
    return {
        "id": f"{it.id}~twin",
        "orig_id": it.id,
        "claim": it.twin.claim,
        "sources": sources,
        "gold": it.twin.gold,
        "perturbation": it.twin.perturbation,
        "label_preserving": it.twin.label_preserving,
        "orig_gold": it.gold,
        "stratum": it.stratum,
        "answerable": it.twin.gold in ("supported", "refuted"),
    }


def _strata_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in records:
        counts[r["stratum"]] = counts.get(r["stratum"], 0) + 1
    return dict(sorted(counts.items()))


def _gold_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = dict.fromkeys(GOLD_VALUES, 0)
    for r in records:
        counts[r["gold"]] += 1
    return counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true", help="write frozen dataset + manifest")
    args = ap.parse_args()

    _load_sources()
    _validate_items(ITEMS)

    gold_records = [_to_record(it) for it in ITEMS]
    twin_records = [tr for it in ITEMS if (tr := _to_twin_record(it)) is not None]
    for orig_id, claim in PARAPHRASE_TWINS:
        it = _ITEM_BY_ID.get(orig_id)
        if it is None:
            raise SystemExit(
                f"BUILD ERROR: PARAPHRASE_TWINS references unknown orig_id {orig_id!r}"
            )
        twin_records.append(
            {
                "id": f"{orig_id}~ptwin",
                "orig_id": orig_id,
                "claim": claim,
                "sources": _resolve_sources(it),
                "gold": it.gold,
                "perturbation": "paraphrase",
                "label_preserving": True,
                "orig_gold": it.gold,
                "stratum": it.stratum,
                "answerable": it.gold in ("supported", "refuted"),
            }
        )

    # Verify verbatim round-trip on every resolved span.
    for r in [*gold_records, *twin_records]:
        for s in r["sources"]:
            src_key = next(
                k for k, p in SOURCES.items() if str(p.relative_to(REPO)) == s["source_id"]
            )
            text = _SOURCE_TEXT[src_key]
            lo, hi = s["location"]["char_start"], s["location"]["char_end"]
            if text[lo:hi] != s["exact_text"]:
                raise SystemExit(
                    f"BUILD ERROR: round-trip failed for {r['id']} in {s['source_id']}"
                )

    gold_counts = _gold_counts(gold_records)
    strata = _strata_counts(gold_records)
    print(f"gold items: {len(gold_records)}  twin items: {len(twin_records)}")
    print(f"gold tri-state: {gold_counts}")
    print(f"strata: {strata}")
    print(f"paraphrase_positive: {sum(1 for r in gold_records if r['paraphrase_positive'])}")
    lp = sum(1 for r in twin_records if r["label_preserving"])
    print(f"twins: label_preserving={lp}  label_flipping={len(twin_records) - lp}")

    # Stratification sanity vs pre-reg targets (warn, don't fail — n>=100 is the gate).
    if len(gold_records) < 100:
        print(f"WARNING: gold n={len(gold_records)} < 100 (pre-reg floor)", file=sys.stderr)

    if not args.write:
        print("\n(dry run — pass --write to freeze)")
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gold_path = OUT_DIR / "gold.jsonl"
    twin_path = OUT_DIR / "twin.jsonl"
    gold_path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in gold_records), encoding="utf-8"
    )
    twin_path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in twin_records), encoding="utf-8"
    )

    def _sha(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    manifest = {
        "name": "document-grounding-gold-v0.1",
        "built_by": "scripts/gold_document_grounding_v0_1.py",
        "gold_n": len(gold_records),
        "twin_n": len(twin_records),
        "gold_tristate": gold_counts,
        "strata": strata,
        "paraphrase_positive_n": sum(1 for r in gold_records if r["paraphrase_positive"]),
        "twin_label_preserving_n": lp,
        "sources": {k: str(p.relative_to(REPO)) for k, p in SOURCES.items()},
        "gold_sha256": _sha(gold_path),
        "twin_sha256": _sha(twin_path),
    }
    manifest_bytes = json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
    manifest["manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"\nfroze dataset -> {OUT_DIR}")
    print(f"  gold.jsonl  sha256 {manifest['gold_sha256'][:16]}…")
    print(f"  twin.jsonl  sha256 {manifest['twin_sha256'][:16]}…")
    print(f"  manifest    sha256 {manifest['manifest_sha256'][:16]}…")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
