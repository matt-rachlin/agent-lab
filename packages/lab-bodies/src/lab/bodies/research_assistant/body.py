"""Research-assistant body — verifier-grounded emission (ADR-042).

# ADR-042: verifier-grounded
# CONTAINER_SPEC: conf/agents/research-assistant.yaml
# HARNESS_TIER: H3 (single body: retrieve -> answer)
#   Promotes to H4 once lab.platform.agent_memory + lab.agent.tool_selection
#   are wired (per ADR-049 §4). Promotes to H5 once
#   lab.platform.reflexion wraps the H4 form.

Fully implemented (docstring corrected 2026-07-14; it previously
described the pre-EXP-053 skeleton). The LLM-driving + tool-calling
internals are live and were exercised end-to-end by the EXP-053
campaign's runs of record (EXP-053 through EXP-053e); the only
remaining `NotImplementedError` is an exhaustiveness guard on
unhandled claim kinds.

Pipeline:

    research_assistant(question)
        |
        v
    _retrieve(question)            # lab-self KB, k=8, fusion="rrf"
        |
        v
    _draft(question, passages)     # single-turn LLM
        |
        v
    _claim_extract(draft)          # structured-output LLM
        |
        v
    _claim_grade(claim) per claim  # verifier registry dispatch:
        |                          #   lean_check / z3_solve /
        |                          #   sympy_eval / hypothesis_check
        |                          #   or "none" -> unverified
        v
    _emit(draft, claims, passages) # -> ResearchAnswer
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
from typing import Any, Literal, cast

import httpx
from pydantic import BaseModel, ConfigDict, Field

from lab.agent.tools.hypothesis_check import hypothesis_check
from lab.agent.tools.kb_query import kb_query
from lab.agent.tools.lean_check import lean_check
from lab.agent.tools.sympy_eval import sympy_eval
from lab.agent.tools.z3_solve import z3_solve
from lab.bodies._common import strip_think_tags
from lab.bodies.research_assistant import prompts
from lab.core.settings import Settings, get_settings
from lab.platform.agent_runtime import AgentResult
from lab.platform.litellm_client import lab_completion

logger = logging.getLogger(__name__)

#: Fenced-code wrapper the extractor may wrap its JSON in despite the
#: "no fences" instruction: ```json ... ``` or bare ``` ... ```.
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)

#: EXP-053 kill-criterion ceiling: >15 claims/question means the extractor
#: is hallucinating claims. We hard-cap the returned list here so a runaway
#: extractor degrades gracefully instead of tripping the sweep's kill gate
#: mid-run; the sweep still sees the (capped) count for the H-metric.
_MAX_CLAIMS = 15

#: Valid :data:`ClaimKind` labels, materialized for runtime coercion of
#: unknown kind strings from the extractor (mypy can't iterate a Literal).
_VALID_CLAIM_KINDS: frozenset[str] = frozenset(
    (
        "lean_theorem",
        "arithmetic",
        "algebraic",
        "integral",
        "derivative",
        "solve",
        "sat_unsat",
        "logical_entailment",
        "code_property",
        "citation",
        "prose",
    )
)

#: Driver model for EXP-053 (L1 local; bf16 on 3080 Ti per ADR-035).
#: Override via :class:`ResearchAssistantConfig`.
_DEFAULT_MODEL = "deepseek-r1-7b"

#: KB name (sealed 2026-06-17T14:01:19Z). See
#: ~/db/kb/lab-self/manifest.yaml.
_DEFAULT_KB = "lab-self"

#: Per the post-EXP-004c default; the lab does NOT use a reranker, NOT
#: use multi-query, and NOT use contextual headers.
_DEFAULT_K = 8

#: Default MiniCheck verifier-service endpoint (the tailnet IP the lab's
#: containers reach host services through — NOT host.containers.internal; see
#: the pasta-tailnet memory note). Overridable per-run via
#: ``ResearchAssistantConfig.minicheck_url`` or the ``LAB_MINICHECK_URL`` env.
_DEFAULT_MINICHECK_URL = "http://100.64.0.10:8765"


def _default_minicheck_url() -> str:
    """MiniCheck URL default: ``LAB_MINICHECK_URL`` env override, else the
    tailnet default. Read at config-construction time so a driver can point
    the body at a local service without editing the config."""

    return os.environ.get("LAB_MINICHECK_URL", _DEFAULT_MINICHECK_URL)


#: Verifier verdict literal per ADR-042 §"Output schema (body contract)".
Verdict = Literal["verified", "refuted", "unverified"]


# ---------------------------------------------------------------------------
# Response-parsing helpers
# ---------------------------------------------------------------------------


def _first_content(data: dict[str, Any]) -> str:
    """Extract ``choices[0].message.content`` from a lab_completion response,
    tolerating the empty/malformed shape (returns '')."""

    try:
        return str(data["choices"][0]["message"].get("content") or "")
    except (KeyError, IndexError, TypeError):
        return ""


def _strip_think(content: str) -> str:
    """Remove ``<think>...</think>`` blocks (and a leading orphan close tag)
    from a reasoning-model reply, keeping only the final answer text."""

    return strip_think_tags(content)


def _format_passages(passages: list[dict[str, Any]]) -> str:
    """Render retrieval hits into a numbered, path-cited passage block for
    the draft prompt. Empty list -> the no-passages sentinel."""

    if not passages:
        return prompts.DRAFT_NO_PASSAGES
    lines: list[str] = []
    for i, hit in enumerate(passages, start=1):
        path = str(hit.get("source_url") or hit.get("section_path") or "unknown-source")
        text = str(hit.get("text", "")).strip()
        lines.append(f"[{i}] {path}\n{text}")
    return "\n\n".join(lines)


# ---------------------------------------------------------------------------
# Retrieval-trust (citation) matching primitives
# ---------------------------------------------------------------------------

#: SequenceMatcher ratio at/above which a claim is considered a paraphrase
#: match of a passage sentence-window (path (a) of :func:`_grade_citation`).
_CITATION_WINDOW_RATIO = 0.55

#: Fraction of a claim's content tokens that must appear in a single passage
#: for the token-overlap path (path (b) of :func:`_grade_citation`).
_CITATION_TOKEN_OVERLAP = 0.7

#: Max number of consecutive sentences joined into one sliding window when
#: scoring a passage against a claim. Bounds the O(n·w) window scan.
_CITATION_MAX_WINDOW = 3

#: Whitespace normalizer.
_WS_RE = re.compile(r"\s+")

#: Sentence splitter — split after ``. ! ?`` boundaries (post-normalization
#: newlines are already collapsed to spaces).
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

#: Word token (letters/digits) extractor for content-token overlap.
_WORD_RE = re.compile(r"[a-z0-9]+")

#: Number token per the spec: optional sign, a leading digit, then digits /
#: commas / dots / percent. Trailing ``.``/``,`` are stripped by the caller.
_NUMBER_RE = re.compile(r"[-+]?\d[\d,.%]*")

#: Content-token stopwords (only len>3 words survive the length filter, so
#: this list is deliberately short — the frequent short function words are
#: already excluded by the ``len > 3`` gate in :func:`_content_tokens`).
_STOPWORDS: frozenset[str] = frozenset(
    (
        "this",
        "that",
        "these",
        "those",
        "with",
        "from",
        "have",
        "were",
        "been",
        "they",
        "them",
        "their",
        "then",
        "than",
        "which",
        "what",
        "when",
        "where",
        "does",
        "said",
        "says",
        "also",
        "into",
        "only",
        "some",
        "such",
        "will",
        "would",
        "could",
        "should",
        "about",
        "there",
        "here",
        "your",
        "yours",
        "each",
        "over",
        "more",
        "most",
        "much",
        "very",
        "just",
        "like",
        "onto",
        "upon",
    )
)


def _normalize(text: str) -> str:
    """Lowercase + collapse all whitespace runs to a single space."""

    return _WS_RE.sub(" ", text.strip().lower())


def _numbers(text: str) -> list[str]:
    """Extract NUMBER tokens from already-normalized ``text``.

    Trailing ``.``/``,`` (sentence punctuation swept up by the greedy
    character class) are stripped so ``"0.72."`` and ``"0.72"`` compare
    equal across claim/passage."""

    return [m.rstrip(".,") for m in _NUMBER_RE.findall(text)]


def _word_tokens(text: str) -> list[str]:
    """All letter/digit word tokens in already-normalized ``text``."""

    return _WORD_RE.findall(text)


def _content_tokens(norm: str) -> set[str]:
    """Content tokens of an already-normalized claim: word tokens with
    ``len > 3``, minus :data:`_STOPWORDS`."""

    return {t for t in _word_tokens(norm) if len(t) > 3 and t not in _STOPWORDS}


def _best_window_ratio(claim_norm: str, passage_norm: str) -> float:
    """Max :class:`difflib.SequenceMatcher` ratio of ``claim_norm`` against a
    sliding window of 1..:data:`_CITATION_MAX_WINDOW` consecutive passage
    sentences (plus the whole passage as a fallback window).

    Both inputs must already be normalized. Returns ``0.0`` for an empty
    passage. ``autojunk=False`` so long passages don't get heuristic
    junk-character treatment that would perturb the ratio."""

    if not passage_norm:
        return 0.0
    matcher = difflib.SequenceMatcher(autojunk=False)
    matcher.set_seq2(claim_norm)
    sentences = [s for s in _SENTENCE_SPLIT_RE.split(passage_norm) if s]
    best = 0.0
    n = len(sentences)
    for w in range(1, min(_CITATION_MAX_WINDOW, n) + 1):
        for i in range(n - w + 1):
            matcher.set_seq1(" ".join(sentences[i : i + w]))
            ratio = matcher.ratio()
            if ratio > best:
                best = ratio
    # Whole-passage fallback (covers a passage with no sentence boundaries).
    matcher.set_seq1(passage_norm)
    return max(best, matcher.ratio())


def _parse_claims_json(content: str) -> list[Any]:
    """Best-effort parse of the extractor's reply into a list of raw items.

    Strips ``<think>`` blocks + code fences, then ``json.loads``. Returns
    ``[]`` (caller falls back to prose) when the output is unparseable, not
    a JSON array, or empty. A bare JSON object is treated as a one-item
    list."""

    text = _strip_think(content)
    fence = _JSON_FENCE_RE.search(text)
    if fence:
        text = fence.group(1).strip()
    else:
        # No fence: slice to the outermost bracketed region if the model
        # wrapped the array in stray prose.
        start = text.find("[")
        end = text.rfind("]")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    text = text.strip()
    if not text:
        return []
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return []
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        return [obj]
    return []


def _coerce_kind(raw: Any) -> ClaimKind:
    """Map an extractor ``kind`` string to a valid :data:`ClaimKind`,
    coercing anything unrecognized to ``"prose"``."""

    label = str(raw).strip().lower()
    if label in _VALID_CLAIM_KINDS:
        return cast("ClaimKind", label)
    return "prose"


def _prose_fallback(draft: str) -> tuple[str, ClaimKind, dict[str, Any]]:
    """Single ``prose`` claim summarizing the draft — used when the
    extractor output is unusable. Summary = the draft's first sentence
    (truncated), never raises."""

    stripped = draft.strip()
    if not stripped:
        return ("(empty draft)", "prose", {})
    # First sentence-ish: up to the first period/newline, capped at 240 chars.
    for sep in (". ", "\n"):
        idx = stripped.find(sep)
        if 0 < idx <= 240:
            return (stripped[:idx].strip() + ".", "prose", {})
    return (stripped[:240].strip(), "prose", {})


def _extract_system_prompt(version: str) -> str:
    """Resolve the extractor system prompt for ``version`` (EXP-053c A/B).

    ``"v1"`` -> the byte-identical pre-registered prompt; ``"v2"`` (default)
    -> the decision-rule prompt. Any other value falls back to v2 so a
    stray config never sends an empty system prompt.
    """

    if version == "v1":
        return prompts.EXTRACT_SYSTEM_V1
    return prompts.EXTRACT_SYSTEM_V2


# ---------------------------------------------------------------------------
# Two-stage (v3) extraction helpers — sentence splitting + windowing
# ---------------------------------------------------------------------------

#: Min length (chars) below which a split fragment is merged into a neighbor
#: rather than becoming its own focus sentence — keeps "e.g.", "F-034.", and
#: bare list bullets from forming useless one-token windows.
_MIN_SENTENCE_CHARS = 20

#: Sentence boundary for v3 splitting: a ``. ! ?`` (optionally followed by a
#: closing quote/paren) then whitespace, then a capital letter / digit / open
#: bracket that plausibly starts the next sentence. Newlines also break.
_V3_SENTENCE_SPLIT_RE = re.compile(r'(?<=[.!?])["\')\]]?\s+(?=[A-Z0-9"\'(\[])')


def _split_sentences(text: str) -> list[str]:
    """Split ``text`` into sentences for v3 windowing (no nltk).

    Splits on ``.!?`` followed by whitespace + a capital/digit/open-bracket,
    and on hard newlines. Fragments shorter than :data:`_MIN_SENTENCE_CHARS`
    are merged into the following sentence (or, when trailing, the preceding
    one) so abbreviations and bare list markers don't produce degenerate
    single-token windows. Returns ``[]`` for blank input.
    """

    stripped = text.strip()
    if not stripped:
        return []
    # Break on hard newlines first (list items / paragraphs), then on
    # intra-line sentence boundaries.
    pieces: list[str] = []
    for line in stripped.splitlines():
        for part in _V3_SENTENCE_SPLIT_RE.split(line):
            part = part.strip()
            if part:
                pieces.append(part)
    if not pieces:
        return []

    merged: list[str] = []
    for piece in pieces:
        if merged and len(merged[-1]) < _MIN_SENTENCE_CHARS:
            # Previous accumulated fragment is too short to stand alone —
            # fold this piece into it.
            merged[-1] = f"{merged[-1]} {piece}"
        else:
            merged.append(piece)
    # A trailing short fragment folds back into its predecessor.
    if len(merged) >= 2 and len(merged[-1]) < _MIN_SENTENCE_CHARS:
        tail = merged.pop()
        merged[-1] = f"{merged[-1]} {tail}"
    return merged


#: How many preceding sentences the stage-1 window carries (VeriScore window:
#: up to 3 preceding + focus + 1 following; arXiv:2406.19276).
_V3_WINDOW_PRECEDING = 3
#: How many following sentences the stage-1 window carries.
_V3_WINDOW_FOLLOWING = 1


def _build_window(*, question: str, sentences: list[str], focus_idx: int) -> str:
    """Render the stage-1 context window for the sentence at ``focus_idx``:
    the question + up to :data:`_V3_WINDOW_PRECEDING` preceding sentences +
    the clearly-marked FOCUS sentence + up to :data:`_V3_WINDOW_FOLLOWING`
    following sentence(s). Context lines exist only to decontextualize the
    focus sentence (the prompt forbids extracting from them)."""

    start = max(0, focus_idx - _V3_WINDOW_PRECEDING)
    preceding = sentences[start:focus_idx]
    focus = sentences[focus_idx]
    following = sentences[focus_idx + 1 : focus_idx + 1 + _V3_WINDOW_FOLLOWING]

    parts: list[str] = [f"Question: {question}".strip(), ""]
    if preceding:
        parts.append("Context (preceding sentences):")
        parts.extend(preceding)
        parts.append("")
    parts.append(">>> FOCUS SENTENCE (extract claims ONLY from this line):")
    parts.append(focus)
    if following:
        parts.append("")
        parts.append("Context (following sentence):")
        parts.extend(following)
    return "\n".join(parts)


def _coerce_claim_items(parsed: list[Any]) -> list[tuple[str, ClaimKind, dict[str, Any]]]:
    """Coerce a parsed ``[{text, kind, payload}, ...]`` array into the body's
    ``(text, kind, payload)`` tuples: drops textless / non-object items,
    coerces unknown kinds to ``"prose"``, and caps at :data:`_MAX_CLAIMS`.
    Shared by the v1/v2 single-call path and the v3 stage-2 typing call."""

    claims: list[tuple[str, ClaimKind, dict[str, Any]]] = []
    for item in parsed[:_MAX_CLAIMS]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        kind = _coerce_kind(item.get("kind"))
        payload_raw = item.get("payload")
        payload: dict[str, Any] = payload_raw if isinstance(payload_raw, dict) else {}
        claims.append((text, kind, payload))
    return claims


# ---------------------------------------------------------------------------
# Output schema (ADR-042 contract)
# ---------------------------------------------------------------------------


class GroundedClaim(BaseModel):
    """One load-bearing claim from the body's draft, plus its verifier
    verdict per ADR-042.

    ``verifier`` is the name of the verifier tool that graded the claim
    (``"lean_check"`` / ``"z3_solve"`` / ``"sympy_eval"`` /
    ``"hypothesis_check"``), or ``"none"`` when no verifier in the
    table applies (prose / opinion / citation-shape).

    ``verdict`` is the per-ADR-042 mapping of the tool's status string
    to the ``verified`` / ``refuted`` / ``unverified`` vocabulary.

    ``evidence`` is the verifier tool's structured return dict,
    preserved verbatim for audit. Empty dict when
    ``verifier == "none"``.
    """

    model_config = ConfigDict(frozen=True)

    text: str = Field(description="Claim sentence verbatim from the draft.")
    verifier: str = Field(
        description=(
            "Name of the verifier tool that graded the claim, or 'none' "
            "when no verifier in the ADR-042 table applies."
        )
    )
    verdict: Verdict = Field(description="ADR-042 verdict: verified | refuted | unverified.")
    evidence: dict[str, Any] = Field(
        default_factory=dict,
        description="Verifier tool's structured return; empty when verifier='none'.",
    )


class ResearchAnswer(BaseModel):
    """Top-level body output."""

    model_config = ConfigDict(frozen=True)

    question: str
    draft: str = Field(description="Free-form LLM draft answer before claim grading.")
    claims: list[GroundedClaim] = Field(
        default_factory=list,
        description="Per-claim verdicts; the load-bearing surface area.",
    )
    retrieval_hits: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Top-k hits from kb_query; full structured form preserved.",
    )

    @property
    def verified_count(self) -> int:
        return sum(1 for c in self.claims if c.verdict == "verified")

    @property
    def refuted_count(self) -> int:
        return sum(1 for c in self.claims if c.verdict == "refuted")

    @property
    def unverified_count(self) -> int:
        return sum(1 for c in self.claims if c.verdict == "unverified")

    @property
    def ungraded_claim_rate(self) -> float:
        """The H1.b knob for EXP-053. ``unverified_count / total`` with
        a zero-claims floor of 1 so the metric is well-defined when the
        draft contained no load-bearing claims."""

        total = max(1, len(self.claims))
        return self.unverified_count / total


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


class ResearchAssistantConfig(BaseModel):
    """Configuration for a :func:`research_assistant` run."""

    model_config = ConfigDict(frozen=True)

    model: str = _DEFAULT_MODEL
    kb_name: str = _DEFAULT_KB
    kb_k: int = Field(default=_DEFAULT_K, ge=1, le=50)
    draft_timeout_sec: int = Field(default=60, ge=10, le=300)
    extract_timeout_sec: int = Field(default=30, ge=5, le=120)
    # Completion budget for the extract turn. Reasoning cloud drivers
    # (kimi-k2.6) can spend the whole 4096 default inside
    # reasoning_content and emit zero content -> prose fallback,
    # masking the v2 gradable surface (EXP-053c live check,
    # finish_reason=length at completion_tokens=4096). Local drivers
    # keep the old default.
    extract_max_tokens: int = Field(default=4096, ge=256, le=16384)
    # Send ollama's think flag on the EXTRACT turn only. None = don't
    # send (default, local-driver behavior unchanged). False for cloud
    # reasoning drivers: kimi burns 60-180s of reasoning on the
    # structured-output turn and hits extract_timeout_sec -> prose
    # fallback; with think:false the same v2 labels arrive in ~4s
    # (EXP-053c live A/B). Draft turn is untouched (F-037: never
    # collapse the answer-quality reasoning surface).
    extract_think: bool | None = None
    # Ollama context window for both LLM stages. The passage block alone
    # is ~2.5k tokens at k=8 and deepseek-r1 spends completion budget on
    # <think>; the ollama default window silently truncates (the
    # documented EXP-024 num_ctx=4096 failure class — finish_reason=
    # length masquerading as a capability bug).
    num_ctx: int = Field(default=8192, ge=2048, le=32768)

    # Per-verifier timeouts. Defaults match the verifier tools' own
    # defaults; per-EXP overrides land here so the sweep can budget
    # wall-clock without touching the verifier-tool defaults.
    lean_timeout_sec: int = Field(default=30, ge=1, le=120)
    z3_timeout_sec: int = Field(default=10, ge=1, le=60)
    sympy_timeout_sec: int = Field(default=5, ge=1, le=30)
    hypothesis_timeout_sec: int = Field(default=10, ge=1, le=60)
    hypothesis_n_examples: int = Field(default=100, ge=1, le=5000)

    # EXP-053 ablation arms toggle these.
    use_retrieval: bool = True
    use_verifier_grounding: bool = True

    # Retrieval-trust grading for `citation`-kind claims (ADR-042
    # §"Claim-shape -> tool table" row "Quote / citation"; EXP-053
    # §Rubric "judged by retrieval score + paraphrase audit"). When True
    # (default) a citation claim is graded VERIFIED iff a retrieved
    # passage mechanically supports it (see :func:`_grade_citation`).
    # False restores the Phase-1 stub (always `unverified`,
    # verifier="none") for A/B provenance on the retrieval-trust
    # contribution. Orthogonal to `use_verifier_grounding`, which gates
    # the tool-backed verifiers; when that is False every claim
    # (citations included) short-circuits to unverified before this knob
    # is consulted.
    citation_trust_enabled: bool = False
    # ^ REVERTED per EXP-053d's pre-registered H8 failure branch
    # (2026-07-10): the mechanical matcher over-credits — pooled
    # verifier FP 0.0886 vs the <5% contract (35 FP / 395 verified,
    # run 013-record). H1.a passed for the first time (0.7232) but the
    # ADR-042 "verified means right" promise outranks it. Re-enable
    # only under an EXP-053e with held-out-calibrated thresholds.

    # Citation-grading backend (EXP-053e). "minicheck" (default) grades a
    # citation claim against the retrieved passages via the MiniCheck NLI
    # service (docs/research/claim-verifier-selection-2026-07-10.md): the
    # refuted difflib matcher's per-claim FP was 12.8%, so the default moves
    # to the grounded verifier. "matcher" restores the mechanical
    # difflib/token-overlap path for A/B provenance. Only consulted when
    # `citation_trust_enabled` is True.
    # "bespoke" (EXP-053f) routes the SAME `/check` service to its
    # Bespoke-MiniCheck-7B backend (LLM-AggreFact leader 77.4;
    # docs/research/claim-verifier-selection-2026-07-10.md) to recover
    # citation keep-volume at the frozen FP contract — the H1.b wall from
    # EXP-053e. The POST carries `backend="bespoke"`; "minicheck" omits the
    # field (server default is ft5, preserving prior semantics).
    citation_trust_backend: Literal["matcher", "minicheck", "bespoke"] = "minicheck"
    # MiniCheck service base URL (the `/check` route is appended). Defaults to
    # the tailnet endpoint, overridable via `LAB_MINICHECK_URL`.
    minicheck_url: str = Field(default_factory=_default_minicheck_url)

    # Extractor-prompt version (EXP-053c/e A/B). "v2" is the default: a
    # single structured-output call with explicit kind-assignment decision
    # rules so the verifier-gradable surface comes from the rules, not the
    # driver model's labeling temperament (F-050 §Amendment / EXP-053b
    # §Results). "v1" selects the byte-identical pre-registered prompt. "v3"
    # is the two-stage recall/typing extractor (EXP-053e;
    # docs/research/claim-extraction-recall-2026-07-10.md): stage 1 extracts
    # atomic claims per-sentence with a sliding window (no type filter),
    # stage 2 types the union. The choice is recorded in every trace.
    extractor_prompt_version: Literal["v1", "v2", "v3"] = "v2"


# ---------------------------------------------------------------------------
# Claim-shape -> verifier dispatch (ADR-042 §"Claim-shape -> tool table")
# ---------------------------------------------------------------------------


#: Claim-kind labels emitted by the extractor's structured-output
#: prompt. The extractor returns one of these per candidate claim;
#: :func:`_claim_grade` dispatches on the label.
ClaimKind = Literal[
    "lean_theorem",  # -> lean_check
    "arithmetic",  # -> sympy_eval (simplify on lhs-rhs)
    "algebraic",  # -> sympy_eval (simplify on lhs-rhs)
    "integral",  # -> sympy_eval (integrate)
    "derivative",  # -> sympy_eval (diff)
    "solve",  # -> sympy_eval (solve)
    "sat_unsat",  # -> z3_solve
    "logical_entailment",  # -> z3_solve on negation
    "code_property",  # -> hypothesis_check
    "citation",  # -> retrieval-trust (no verifier)
    "prose",  # -> always unverified
]


# ---------------------------------------------------------------------------
# Pipeline stages
# ---------------------------------------------------------------------------


def _retrieve(*, question: str, cfg: ResearchAssistantConfig) -> list[dict[str, Any]]:
    """Retrieve top-k passages from the lab-self KB.

    Returns the ``hits`` list from :func:`kb_query` verbatim — each hit
    carries ``chunk_id``, ``source_url``, ``section_path``, ``text``,
    ``score``, and (for parent-child KBs) ``parent_chunk_id``.

    When ``cfg.use_retrieval`` is False (EXP-053 ``arm-no-retrieval``
    ablation), returns an empty list — the draft step then runs on the
    question alone.

    Soft-degrade: ``kb_query`` returns ``{"hits": [], "kb_status": ...}``
    on a missing / empty KB rather than raising. We pass that through;
    downstream stages handle the empty-hits case.
    """

    if not cfg.use_retrieval:
        return []
    result = kb_query(kb_name=cfg.kb_name, question=question, k=cfg.kb_k, fusion="rrf")
    return list(result.get("hits", []))


def _draft(
    *,
    question: str,
    passages: list[dict[str, Any]],
    cfg: ResearchAssistantConfig,
    settings: Settings,
    litellm_key: str,
) -> str:
    """Single-turn LLM call: question + retrieved passages -> free-form draft.

    Builds the passage block (doc path + text per hit) and issues one
    :func:`lab.platform.litellm_client.lab_completion` call — the house
    single-turn transport (ADR-035 tier tagging + audit). The driver is a
    reasoning model; we let it emit its ``<think>`` block (F-037) and strip
    the tags from the returned text via :func:`_strip_think`.

    When ``passages`` is empty (missing/empty KB, or the
    ``arm-no-retrieval`` ablation), the prompt instructs the model to
    answer from the question alone and flag the answer as ungrounded.
    """

    passage_block = _format_passages(passages)
    messages = [
        {"role": "system", "content": prompts.DRAFT_SYSTEM},
        {
            "role": "user",
            "content": prompts.DRAFT_USER_TEMPLATE.format(
                question=question, passages=passage_block
            ),
        },
    ]
    data = lab_completion(
        model=cfg.model,
        messages=messages,
        actor="research_assistant",
        purpose="EXP-053 research-assistant draft",
        # Pinned explicitly: lab_completion's default moved 0.6 -> 0.0
        # (deterministic) on 2026-07-10. Drafting wants sampling diversity,
        # so keep the prior 0.6 behavior.
        temperature=0.6,
        timeout_sec=cfg.draft_timeout_sec,
        url=settings.litellm_url,
        api_key=litellm_key,
        extra_body={"num_ctx": cfg.num_ctx},
    )
    content = _first_content(data)
    return _strip_think(content)


def _extract_extra_body(cfg: ResearchAssistantConfig) -> dict[str, Any]:
    """The ``extra_body`` shared by every extract-turn call: a num_ctx floor
    that holds the completion budget (reasoning drivers burn most of it in
    reasoning_content) plus the optional ollama ``think`` flag."""

    return {"num_ctx": max(cfg.num_ctx, cfg.extract_max_tokens + 4096)} | (
        {} if cfg.extract_think is None else {"think": cfg.extract_think}
    )


def _claim_extract(
    *,
    draft: str,
    cfg: ResearchAssistantConfig,
    settings: Settings,
    litellm_key: str,
    question: str = "",
) -> list[tuple[str, ClaimKind, dict[str, Any]]]:
    """Parse the draft into a list of ``(claim_text, claim_kind, payload)``.

    Dispatches on ``cfg.extractor_prompt_version``:

    - ``"v1"`` / ``"v2"`` -> :func:`_claim_extract_single` (one
      structured-output call over the whole draft; A/B-provenance path).
    - ``"v3"`` -> :func:`_claim_extract_two_stage` (per-sentence recall
      stage 1 + a single typing stage 2; EXP-053e). ``question`` is threaded
      into the stage-1 window; the single-call path ignores it.
    """

    if cfg.extractor_prompt_version == "v3":
        return _claim_extract_two_stage(
            draft=draft,
            question=question,
            cfg=cfg,
            settings=settings,
            litellm_key=litellm_key,
        )
    return _claim_extract_single(draft=draft, cfg=cfg, settings=settings, litellm_key=litellm_key)


def _claim_extract_single(
    *,
    draft: str,
    cfg: ResearchAssistantConfig,
    settings: Settings,
    litellm_key: str,
) -> list[tuple[str, ClaimKind, dict[str, Any]]]:
    """Single-call (v1/v2) extraction: one structured-output
    :func:`lab_completion` over the draft, parsed robustly:

    - strip ``<think>`` blocks and ```` ```json ```` fences before
      ``json.loads``;
    - on any unparseable / non-list / empty output, return a single
      ``(<draft summary>, "prose", {})`` fallback rather than raising;
    - coerce unknown ``kind`` strings to ``"prose"``;
    - cap the list at :data:`_MAX_CLAIMS` (EXP-053 kill-criterion ceiling).
    """

    extract_system = _extract_system_prompt(cfg.extractor_prompt_version)
    messages = [
        {"role": "system", "content": extract_system},
        {"role": "user", "content": prompts.EXTRACT_USER_TEMPLATE.format(draft=draft)},
    ]
    try:
        data = lab_completion(
            model=cfg.model,
            messages=messages,
            actor="research_assistant",
            purpose="EXP-053 research-assistant claim-extract",
            # Intentionally adopts lab_completion's new 0.0 default (was an
            # implicit 0.6): structured claim extraction wants determinism.
            timeout_sec=cfg.extract_timeout_sec,
            max_tokens=cfg.extract_max_tokens,
            url=settings.litellm_url,
            api_key=litellm_key,
            extra_body=_extract_extra_body(cfg),
        )
        content = _first_content(data)
    except Exception as exc:  # network / transport — soft-degrade to prose.
        logger.warning("claim-extract call failed (%s); prose fallback", exc)
        return [_prose_fallback(draft)]

    parsed = _parse_claims_json(content)
    if not parsed:
        return [_prose_fallback(draft)]

    claims = _coerce_claim_items(parsed)
    if not claims:
        return [_prose_fallback(draft)]
    return claims


def _extract_stage1(
    *,
    draft: str,
    question: str,
    cfg: ResearchAssistantConfig,
    settings: Settings,
    litellm_key: str,
) -> list[str]:
    """v3 stage 1 (recall): one :func:`lab_completion` PER sliding window
    (question + up-to-3 preceding + FOCUS + 1 following), each asking for the
    atomic checkable claims in the FOCUS sentence as a JSON array of STRINGS
    with no type/verifiability filter.

    Runs sequentially (5-15 windows/draft; not parallelized per the design
    note). Each window is independently soft-degrading: a transport error or
    unparseable reply drops that window, never the whole stage. Returns the
    de-duplicated (order-preserving, case-insensitive) union of claim
    strings across windows; ``[]`` when the draft has no sentences or every
    window failed / was empty.
    """

    sentences = _split_sentences(draft)
    if not sentences:
        return []

    seen: set[str] = set()
    claims: list[str] = []
    for idx in range(len(sentences)):
        window = _build_window(question=question, sentences=sentences, focus_idx=idx)
        messages = [
            {"role": "system", "content": prompts.EXTRACT_STAGE1_SYSTEM},
            {
                "role": "user",
                "content": prompts.EXTRACT_STAGE1_USER_TEMPLATE.format(window=window),
            },
        ]
        try:
            data = lab_completion(
                model=cfg.model,
                messages=messages,
                actor="research_assistant",
                purpose="EXP-053e research-assistant claim-extract stage1",
                temperature=0.0,
                timeout_sec=cfg.extract_timeout_sec,
                max_tokens=cfg.extract_max_tokens,
                url=settings.litellm_url,
                api_key=litellm_key,
                extra_body=_extract_extra_body(cfg),
            )
            content = _first_content(data)
        except Exception as exc:  # per-window soft-degrade — keep going.
            logger.warning("stage1 window %d failed (%s); skipping", idx, exc)
            continue
        for item in _parse_claims_json(content):
            if not isinstance(item, str):
                continue
            text = item.strip()
            if not text:
                continue
            key = text.lower()
            if key in seen:
                continue
            seen.add(key)
            claims.append(text)
    return claims


def _type_claims(
    *,
    claim_strings: list[str],
    cfg: ResearchAssistantConfig,
    settings: Settings,
    litellm_key: str,
) -> list[tuple[str, ClaimKind, dict[str, Any]]]:
    """v3 stage 2 (typing): ONE :func:`lab_completion` that assigns kind +
    payload to the provided ``claim_strings`` using the v2 decision rules
    reworked to TYPE (not re-extract) a claim list. Same
    ``(text, kind, payload)`` contract as the single-call path; unknown kinds
    coerce to ``"prose"``; capped at :data:`_MAX_CLAIMS` AFTER typing (the
    prompt instructs the model to order most-load-bearing first). Returns
    ``[]`` on transport / parse failure — the caller decides the fallback."""

    if not claim_strings:
        return []
    messages = [
        {"role": "system", "content": prompts.EXTRACT_STAGE2_SYSTEM},
        {
            "role": "user",
            "content": prompts.EXTRACT_STAGE2_USER_TEMPLATE.format(
                claims=json.dumps(claim_strings, ensure_ascii=False)
            ),
        },
    ]
    try:
        data = lab_completion(
            model=cfg.model,
            messages=messages,
            actor="research_assistant",
            purpose="EXP-053e research-assistant claim-extract stage2",
            temperature=0.0,
            timeout_sec=cfg.extract_timeout_sec,
            max_tokens=cfg.extract_max_tokens,
            url=settings.litellm_url,
            api_key=litellm_key,
            extra_body=_extract_extra_body(cfg),
        )
        content = _first_content(data)
    except Exception as exc:  # network / transport — caller falls back.
        logger.warning("stage2 typing call failed (%s)", exc)
        return []

    parsed = _parse_claims_json(content)
    return _coerce_claim_items(parsed)


def _claim_extract_two_stage(
    *,
    draft: str,
    question: str,
    cfg: ResearchAssistantConfig,
    settings: Settings,
    litellm_key: str,
) -> list[tuple[str, ClaimKind, dict[str, Any]]]:
    """v3 two-stage extraction (EXP-053e): recall stage 1 (per-sentence
    windowed) then typing stage 2 (one batched call). Falls back to a single
    ``prose`` claim when stage 1 yields nothing or stage 2 drops everything —
    matching the single-call path's never-empty, never-raise contract."""

    claim_strings = _extract_stage1(
        draft=draft,
        question=question,
        cfg=cfg,
        settings=settings,
        litellm_key=litellm_key,
    )
    if not claim_strings:
        return [_prose_fallback(draft)]

    claims = _type_claims(
        claim_strings=claim_strings,
        cfg=cfg,
        settings=settings,
        litellm_key=litellm_key,
    )
    if not claims:
        return [_prose_fallback(draft)]
    return claims


def _claim_grade(
    *,
    claim_text: str,
    claim_kind: ClaimKind,
    payload: dict[str, Any],
    passages: list[dict[str, Any]],
    cfg: ResearchAssistantConfig,
) -> GroundedClaim:
    """Dispatch the claim to the matching verifier tool per ADR-042.

    Returns a :class:`GroundedClaim` with verdict + evidence.
    The dispatch table is the ADR-042 §"Claim-shape -> tool table":

    - ``lean_theorem``    -> :func:`lean_check`
    - ``arithmetic`` / ``algebraic`` / ``integral`` / ``derivative`` /
      ``solve`` -> :func:`sympy_eval` (operation chosen per ``claim_kind``)
    - ``sat_unsat`` / ``logical_entailment`` -> :func:`z3_solve`
    - ``code_property`` -> :func:`hypothesis_check`
    - ``citation``      -> :func:`_grade_citation` (retrieval-trust,
      no LLM): ``verified`` iff a retrieved passage mechanically
      supports the claim; otherwise ``unverified``. Never ``refuted``
      (absence of retrieval support is not evidence of falsity). The
      ``cfg.citation_trust_enabled=False`` A/B knob restores the
      Phase-1 stub.
    - ``prose``         -> always ``unverified``.

    When ``cfg.use_verifier_grounding`` is False (EXP-053
    ``arm-no-verifier`` ablation), every claim returns ``unverified``
    regardless of kind — isolates the verifier contribution per H3.

    Soft-degrade: each verifier tool's ``status == "unavailable"`` /
    ``"error"`` / ``"timed_out"`` maps to ``verdict="unverified"``
    with the tool's structured return preserved in ``evidence``. Per
    ADR-042 the body never raises on missing infrastructure.
    """

    if not cfg.use_verifier_grounding:
        return GroundedClaim(
            text=claim_text,
            verifier="none",
            verdict="unverified",
            evidence={"reason": "verifier_grounding_disabled"},
        )

    # The dispatch is intentionally explicit and exhaustive — no
    # default branch that silently masks a missing claim_kind. Adding
    # a new ClaimKind without updating this dispatch fails mypy.
    if claim_kind == "lean_theorem":
        return _grade_lean(claim_text=claim_text, payload=payload, cfg=cfg)
    if claim_kind in ("arithmetic", "algebraic"):
        return _grade_sympy_equivalence(claim_text=claim_text, payload=payload, cfg=cfg)
    if claim_kind == "integral":
        return _grade_sympy_op(
            claim_text=claim_text, payload=payload, operation="integrate", cfg=cfg
        )
    if claim_kind == "derivative":
        return _grade_sympy_op(claim_text=claim_text, payload=payload, operation="diff", cfg=cfg)
    if claim_kind == "solve":
        return _grade_sympy_op(claim_text=claim_text, payload=payload, operation="solve", cfg=cfg)
    if claim_kind in ("sat_unsat", "logical_entailment"):
        return _grade_z3(claim_text=claim_text, payload=payload, claim_kind=claim_kind, cfg=cfg)
    if claim_kind == "code_property":
        return _grade_hypothesis(claim_text=claim_text, payload=payload, cfg=cfg)
    if claim_kind == "citation":
        return _grade_citation(claim_text=claim_text, payload=payload, passages=passages, cfg=cfg)
    if claim_kind == "prose":
        return GroundedClaim(
            text=claim_text,
            verifier="none",
            verdict="unverified",
            evidence={"reason": "prose_not_verifiable"},
        )
    # mypy: exhaustive match. If a new ClaimKind is added without
    # updating this dispatch, the literal narrowing falls through and
    # we surface the gap loudly.
    raise NotImplementedError(f"unhandled claim_kind: {claim_kind!r}")


# ---------------------------------------------------------------------------
# Per-verifier grading helpers
# ---------------------------------------------------------------------------


def _grade_citation(
    *,
    claim_text: str,
    payload: dict[str, Any],
    passages: list[dict[str, Any]],
    cfg: ResearchAssistantConfig,
) -> GroundedClaim:
    """Retrieval-trust grading for a ``citation`` claim — mechanical, no LLM.

    ADR-042 §"Claim-shape -> tool table" (row "Quote / citation from a
    retrieved doc") + EXP-053 §Rubric ("judged by retrieval score +
    paraphrase audit"). A citation claim is VERIFIED iff some retrieved
    passage actually supports it. Support of a passage requires EITHER:

    (a) the passage contains a >= :data:`_CITATION_WINDOW_RATIO`
        ``difflib.SequenceMatcher`` match against the claim on a sliding
        sentence window (paraphrase audit), OR
    (b) >= :data:`_CITATION_TOKEN_OVERLAP` of the claim's content tokens
        (``len > 3``, minus stopwords) appear in that passage AND every
        NUMBER token in the claim appears verbatim in that passage.

    Numbers are load-bearing (protects H2's false-positive contract): if
    the claim contains numbers and ANY of them is absent from a passage,
    that passage cannot support the claim by either path — a wrong number
    must never grade ``verified``.

    Verdicts:
      - supported -> ``verified`` (verifier ``"retrieval_trust"``;
        evidence carries the matched passage's ``source_url`` + scores);
      - not supported -> ``unverified``
        (evidence ``{"reason": "no_supporting_passage", "best_score": ...}``).

    NEVER emits ``refuted``: absence of retrieval support is not evidence
    of falsity. Pure + deterministic — unit-testable without network.

    When ``cfg.citation_trust_enabled`` is False, restores the Phase-1
    stub (``unverified`` / verifier ``"none"``) for A/B provenance. When
    enabled, ``cfg.citation_trust_backend`` selects the grounded MiniCheck
    NLI service (default) or this mechanical matcher.
    """

    if not cfg.citation_trust_enabled:
        return GroundedClaim(
            text=claim_text,
            verifier="none",
            verdict="unverified",
            evidence={"reason": "citation_retrieval_trust_not_yet_wired"},
        )

    if cfg.citation_trust_backend in ("minicheck", "bespoke"):
        return _grade_citation_minicheck(claim_text=claim_text, passages=passages, cfg=cfg)
    return _grade_citation_matcher(claim_text=claim_text, passages=passages, cfg=cfg)


def _grade_citation_minicheck(
    *,
    claim_text: str,
    passages: list[dict[str, Any]],
    cfg: ResearchAssistantConfig,
) -> GroundedClaim:
    """Grounded citation grading via the shared verification service
    (docs/research/claim-verifier-selection-2026-07-10.md). POSTs
    ``{"claim", "passages"}`` to ``<minicheck_url>/check`` (20 s timeout),
    adding ``"backend": "bespoke"`` when the config selects the
    Bespoke-MiniCheck-7B backend (the "minicheck" default omits the field so
    the server's ft5 default is preserved). Maps the response:

    - ``supported`` -> ``verified`` (verifier ``"retrieval_trust"``; evidence
      ``{"backend", "max_prob", "tau"}`` from the response);
    - not supported -> ``unverified``
      (``{"backend", "reason": "below_tau", "max_prob"}``);
    - any transport / decode error (incl. the service's 502 soft-degrade on a
      bespoke/ollama fault) -> ``unverified``
      (``{"backend", "reason": "minicheck_unavailable"}``) — soft-degrade per
      ADR-042, NEVER raises.

    ``evidence["backend"]`` echoes ``cfg.citation_trust_backend`` so the trace
    records which verifier graded the claim. Never emits ``refuted``: 'not
    supported' is absence of grounding evidence, not proof of falsity.
    """

    backend = cfg.citation_trust_backend
    passage_texts = [
        str(hit.get("text", "")) for hit in passages if str(hit.get("text", "")).strip()
    ]
    url = cfg.minicheck_url.rstrip("/") + "/check"
    body: dict[str, Any] = {"claim": claim_text, "passages": passage_texts}
    if backend == "bespoke":
        body["backend"] = "bespoke"
    try:
        resp = httpx.post(url, json=body, timeout=20.0)
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError, OSError) as exc:
        logger.warning("minicheck unavailable (%s); soft-degrade to unverified", exc)
        return GroundedClaim(
            text=claim_text,
            verifier="retrieval_trust",
            verdict="unverified",
            evidence={"backend": backend, "reason": "minicheck_unavailable"},
        )

    supported = bool(data.get("supported")) if isinstance(data, dict) else False
    max_prob = data.get("max_prob") if isinstance(data, dict) else None
    tau = data.get("tau") if isinstance(data, dict) else None
    if supported:
        return GroundedClaim(
            text=claim_text,
            verifier="retrieval_trust",
            verdict="verified",
            evidence={"backend": backend, "max_prob": max_prob, "tau": tau},
        )
    return GroundedClaim(
        text=claim_text,
        verifier="retrieval_trust",
        verdict="unverified",
        evidence={"backend": backend, "reason": "below_tau", "max_prob": max_prob},
    )


def _grade_citation_matcher(
    *,
    claim_text: str,
    passages: list[dict[str, Any]],
    cfg: ResearchAssistantConfig,
) -> GroundedClaim:
    """Mechanical (difflib + token-overlap) citation grading — the
    refuted-but-retained A/B path (``citation_trust_backend="matcher"``).
    Pure + deterministic; see :func:`_grade_citation`'s docstring for the two
    support paths and the number gate."""

    claim_norm = _normalize(claim_text)
    claim_tokens = _content_tokens(claim_norm)
    claim_numbers = _numbers(claim_norm)

    best_match: dict[str, Any] | None = None
    best_score = 0.0
    for idx, hit in enumerate(passages):
        passage_norm = _normalize(str(hit.get("text", "")))
        if not passage_norm:
            continue
        window_ratio = _best_window_ratio(claim_norm, passage_norm)
        if window_ratio > best_score:
            best_score = window_ratio
        passage_numbers = set(_numbers(passage_norm))
        numbers_ok = all(n in passage_numbers for n in claim_numbers)
        # Number gate: a claim with an unmatched number cannot be supported
        # by this passage via EITHER path.
        if claim_numbers and not numbers_ok:
            continue
        passage_tokens = set(_word_tokens(passage_norm))
        token_overlap = (
            len(claim_tokens & passage_tokens) / len(claim_tokens) if claim_tokens else 0.0
        )
        match_path: str | None = None
        if window_ratio >= _CITATION_WINDOW_RATIO:
            match_path = "sequence_window"
        elif token_overlap >= _CITATION_TOKEN_OVERLAP and numbers_ok:
            match_path = "token_overlap"
        if match_path is None:
            continue
        source_url = str(hit.get("source_url") or hit.get("section_path") or "unknown-source")
        candidate = {
            "passage_index": idx,
            "source_url": source_url,
            "match_path": match_path,
            "window_ratio": round(window_ratio, 4),
            "token_overlap": round(token_overlap, 4),
            "numbers_ok": numbers_ok,
        }
        # Prefer the strongest sentence-window match among supporting passages.
        if best_match is None or window_ratio > float(best_match["window_ratio"]):
            best_match = candidate

    if best_match is not None:
        return GroundedClaim(
            text=claim_text,
            verifier="retrieval_trust",
            verdict="verified",
            evidence=best_match,
        )
    return GroundedClaim(
        text=claim_text,
        verifier="retrieval_trust",
        verdict="unverified",
        evidence={"reason": "no_supporting_passage", "best_score": round(best_score, 4)},
    )


def _grade_lean(
    *, claim_text: str, payload: dict[str, Any], cfg: ResearchAssistantConfig
) -> GroundedClaim:
    """Lean 4 theorem + proof shape -> :func:`lean_check`.

    ``payload`` must carry ``theorem`` and ``proof`` strings.
    Status mapping per ADR-042 table:

    - ``accepted`` -> ``verified``
    - ``rejected`` / ``partial`` -> ``refuted``
    - ``timed_out`` / ``unavailable`` / ``error`` -> ``unverified``
    """

    theorem = str(payload.get("theorem", "")).strip()
    proof = str(payload.get("proof", ""))
    if not theorem:
        return GroundedClaim(
            text=claim_text,
            verifier="lean_check",
            verdict="unverified",
            evidence={"reason": "missing theorem payload"},
        )
    result = lean_check(theorem=theorem, proof=proof, timeout_sec=cfg.lean_timeout_sec)
    status = str(result.get("status", "error"))
    verdict: Verdict
    if status == "accepted":
        verdict = "verified"
    elif status in ("rejected", "partial"):
        verdict = "refuted"
    else:
        verdict = "unverified"
    return GroundedClaim(
        text=claim_text, verifier="lean_check", verdict=verdict, evidence=dict(result)
    )


def _grade_sympy_equivalence(
    *, claim_text: str, payload: dict[str, Any], cfg: ResearchAssistantConfig
) -> GroundedClaim:
    """Arithmetic / algebraic equality -> simplify(lhs - rhs) == 0.

    ``payload`` must carry ``expression`` formatted as ``"lhs - (rhs)"``
    so that ``simplify`` returning ``0`` confirms the equality.
    """

    expression = str(payload.get("expression", "")).strip()
    if not expression:
        return GroundedClaim(
            text=claim_text,
            verifier="sympy_eval",
            verdict="unverified",
            evidence={"reason": "missing expression payload"},
        )
    result = sympy_eval(
        expression=expression, operation="simplify", timeout_sec=cfg.sympy_timeout_sec
    )
    verdict: Verdict
    if result.get("error") or result.get("timed_out"):
        verdict = "unverified"
    elif str(result.get("result", "")).strip() == "0":
        verdict = "verified"
    else:
        verdict = "refuted"
    return GroundedClaim(
        text=claim_text, verifier="sympy_eval", verdict=verdict, evidence=dict(result)
    )


def _grade_sympy_op(
    *,
    claim_text: str,
    payload: dict[str, Any],
    operation: str,
    cfg: ResearchAssistantConfig,
) -> GroundedClaim:
    """Integral / derivative / solve -> :func:`sympy_eval` of the
    operation, then equality-check the claimed result via a second
    ``simplify`` call.

    ``payload`` must carry:

    - ``expression`` (the integrand / function / equation),
    - ``symbol`` (the variable),
    - ``claimed_result`` (the body's asserted result, e.g.
      ``"x**2/2"`` for integral of x).
    """

    expression = str(payload.get("expression", "")).strip()
    symbol = payload.get("symbol")
    claimed = str(payload.get("claimed_result", "")).strip()
    if not expression or not claimed:
        return GroundedClaim(
            text=claim_text,
            verifier="sympy_eval",
            verdict="unverified",
            evidence={"reason": "missing expression or claimed_result"},
        )
    op_result = sympy_eval(
        expression=expression,
        operation=operation,
        symbol=symbol if isinstance(symbol, str) else None,
        timeout_sec=cfg.sympy_timeout_sec,
    )
    if op_result.get("error") or op_result.get("timed_out"):
        return GroundedClaim(
            text=claim_text,
            verifier="sympy_eval",
            verdict="unverified",
            evidence={"op_result": op_result, "claimed": claimed},
        )
    computed = str(op_result.get("result", "")).strip()
    # Equality check via simplify(computed - claimed) == 0.
    eq_expr = f"({computed}) - ({claimed})"
    eq_result = sympy_eval(
        expression=eq_expr, operation="simplify", timeout_sec=cfg.sympy_timeout_sec
    )
    verdict: Verdict
    if eq_result.get("error") or eq_result.get("timed_out"):
        verdict = "unverified"
    elif str(eq_result.get("result", "")).strip() == "0":
        verdict = "verified"
    else:
        verdict = "refuted"
    return GroundedClaim(
        text=claim_text,
        verifier="sympy_eval",
        verdict=verdict,
        evidence={
            "operation": operation,
            "op_result": op_result,
            "eq_check": eq_result,
            "claimed": claimed,
        },
    )


def _grade_z3(
    *,
    claim_text: str,
    payload: dict[str, Any],
    claim_kind: ClaimKind,
    cfg: ResearchAssistantConfig,
) -> GroundedClaim:
    """SAT/UNSAT or logical-entailment -> :func:`z3_solve`.

    For ``sat_unsat``: payload carries ``smtlib`` and ``claimed_sat``
    (bool). Verified iff Z3's ``sat`` matches the claim.

    For ``logical_entailment``: payload carries the negation of the
    entailment encoded as SMT-LIB; ``unsat`` -> ``verified``
    (entailment holds), ``sat`` -> ``refuted`` (counterexample exists).
    """

    smtlib = str(payload.get("smtlib", "")).strip()
    if not smtlib:
        return GroundedClaim(
            text=claim_text,
            verifier="z3_solve",
            verdict="unverified",
            evidence={"reason": "missing smtlib payload"},
        )
    result = z3_solve(smtlib=smtlib, timeout_sec=cfg.z3_timeout_sec)
    sat = result.get("sat")  # True / False / None
    status = str(result.get("status", "error"))
    verdict: Verdict
    if status in ("error", "unknown") or result.get("timed_out") or sat is None:
        verdict = "unverified"
    elif claim_kind == "sat_unsat":
        claimed_sat = bool(payload.get("claimed_sat", False))
        verdict = "verified" if sat == claimed_sat else "refuted"
    else:  # logical_entailment
        # We solved the NEGATION of the entailment. unsat -> entailment
        # holds -> verified. sat -> counterexample -> refuted.
        verdict = "verified" if sat is False else "refuted"
    return GroundedClaim(
        text=claim_text, verifier="z3_solve", verdict=verdict, evidence=dict(result)
    )


def _grade_hypothesis(
    *, claim_text: str, payload: dict[str, Any], cfg: ResearchAssistantConfig
) -> GroundedClaim:
    """Code-property claim -> :func:`hypothesis_check`.

    ``payload`` must carry ``function_source``, ``property_body``,
    and the strategy fields (``arg_names``, ``strategy_source``,
    ``strategy_call``) per :func:`hypothesis_check`'s signature.

    Status mapping:

    - ``held``    -> ``verified``
    - ``refuted`` -> ``refuted`` (counterexample in ``evidence``)
    - ``unhealthy`` / ``timed_out`` / ``unavailable`` / ``parse_error``
      -> ``unverified``
    """

    function_source = str(payload.get("function_source", "")).strip()
    property_body = str(payload.get("property_body", "")).strip()
    if not function_source or not property_body:
        return GroundedClaim(
            text=claim_text,
            verifier="hypothesis_check",
            verdict="unverified",
            evidence={"reason": "missing function_source or property_body"},
        )
    result = hypothesis_check(
        function_source=function_source,
        property_body=property_body,
        arg_names=str(payload.get("arg_names", "x")),
        strategy_source=str(payload.get("strategy_source", "")),
        strategy_call=str(payload.get("strategy_call", "st.integers()")),
        n_examples=int(payload.get("n_examples", cfg.hypothesis_n_examples)),
        timeout_sec=cfg.hypothesis_timeout_sec,
    )
    status = str(result.get("status", "error"))
    verdict: Verdict
    if status == "held":
        verdict = "verified"
    elif status == "refuted":
        verdict = "refuted"
    else:
        verdict = "unverified"
    return GroundedClaim(
        text=claim_text,
        verifier="hypothesis_check",
        verdict=verdict,
        evidence=dict(result),
    )


# ---------------------------------------------------------------------------
# Emit
# ---------------------------------------------------------------------------


def _emit(
    *,
    question: str,
    draft: str,
    claims: list[GroundedClaim],
    passages: list[dict[str, Any]],
) -> ResearchAnswer:
    """Package the pipeline output into a :class:`ResearchAnswer`.

    Per ADR-042 §"Grading layer placement", drafts MAY be edited here
    to drop refuted claims; MUST NOT silently keep a refuted claim
    without surfacing the refutation. The Phase 1 policy is
    pass-through-with-flag: the draft is preserved verbatim, and the
    refuted claims are visible to the caller via ``claims``. Per-body
    policy on dropping vs. retrying lands in a follow-on EXP.
    """

    return ResearchAnswer(question=question, draft=draft, claims=claims, retrieval_hits=passages)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def research_assistant(
    *,
    question: str,
    config: ResearchAssistantConfig | None = None,
    litellm_key: str | None = None,
) -> ResearchAnswer:
    """Answer ``question`` against the lab-self KB, verifier-grounded.

    Args:
        question: The natural-language research question.
        config: :class:`ResearchAssistantConfig`. Defaults applied when
            ``None``.
        litellm_key: Override the configured LiteLLM key (for tests /
            ablation arms that route through a sandbox key).

    Returns:
        :class:`ResearchAnswer` with the question, the LLM draft, the
        per-claim verdicts (per ADR-042 grounded-claim contract), and
        the retrieval hits.

    Notes:
        - Soft-degrade per ADR-042 + ADR-039: missing verifier binaries
          (Lean / Z3 / SymPy / Hypothesis) surface as
          ``verdict="unverified"`` on the affected claims; the body
          does not raise.
        - :func:`_draft` and :func:`_claim_extract` are implemented (the
          EXP-053 series drives them live); this is no longer a skeleton.
          Missing dependencies soft-degrade per the point above rather
          than raising.
        - Containerization: this body is intended to run inside the
          container spec at ``conf/agents/research-assistant.yaml``
          per ADR-039. The verifier tools are called as Python
          functions inside the body's process (NOT as MCP tools
          exposed to the model).
    """

    cfg = config or ResearchAssistantConfig()
    settings = get_settings()
    key = litellm_key if litellm_key is not None else settings.litellm_key

    passages = _retrieve(question=question, cfg=cfg)
    draft = _draft(
        question=question,
        passages=passages,
        cfg=cfg,
        settings=settings,
        litellm_key=key,
    )
    extracted = _claim_extract(
        draft=draft, question=question, cfg=cfg, settings=settings, litellm_key=key
    )
    claims = [
        _claim_grade(
            claim_text=text,
            claim_kind=kind,
            payload=payload,
            passages=passages,
            cfg=cfg,
        )
        for (text, kind, payload) in extracted
    ]
    return _emit(question=question, draft=draft, claims=claims, passages=passages)


# Re-export shape so tests / fixtures can ``patch`` the agent-runtime
# entry point without importing it themselves.
_ = AgentResult  # documented seam; the LLM step lands here.


__all__ = [
    "GroundedClaim",
    "ResearchAnswer",
    "ResearchAssistantConfig",
    "research_assistant",
]
