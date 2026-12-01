"""Query-side rewriting (ADR-047, 2026-06-20).

Pluggable pre-retrieval stage. Wraps two candidate rewrite modes:

.. warning::

   **No rewrite mode is certified for production (CF-04, 2026-07-16).** The
   ADR-047 value gate (EXP-057) is a scheduled GPU run that has not executed,
   so :data:`CERTIFIED_MODES` is ``{"raw"}`` and :func:`make_rewriter` refuses
   to select ``hyde`` or ``multi_query`` on the production path — a
   disabled-but-callable flag is not "off". The rewrite classes remain fully
   constructable so the EXP-057 measurement driver can exercise them via
   ``allow_uncertified=True``; certifying a mode is a one-line change to
   :data:`CERTIFIED_MODES` plus an ADR-047 §Status update once EXP-057 passes.
   The single sanctioned injection boundary for the rewriter LLM is the
   :class:`RewriterLLM` protocol (defined here, in ``lab.rag`` — the lower
   layer — and injected from an allowed higher layer, so the ADR-017 import DAG
   stays acyclic).

- ``hyde`` — Hypothetical Document Embeddings (Gao et al., 2022).
  Generate a hypothetical answer to the query, embed *that*, search
  the corpus on the hypothetical-answer vector. Reduces query-side
  surface fragility (F-035) by moving the dense match into the
  semantic space the corpus actually lives in.
- ``multi_query`` — Multi-Query Expansion. Generate N reformulations
  of the query, retrieve top-k for each, dedup-fuse the candidate
  lists via Reciprocal Rank Fusion (Cormack et al., 2009).

Both modes share one interface (:class:`QueryRewriter`) so the
retrieval pipeline picks a strategy with one env flag instead of
branching on per-module code paths.

Pairs with :mod:`lab.rag.index` (which does the hybrid retrieval) and
ADR-040's contextual-retrieval + reranker stack — all three layers
compose cleanly. See ADR-047 for the composition diagram.

This module does **not** call any LLM in tests / unit-test runs — the
LLM call sites are stubbed behind ``_call_rewriter_llm``, which the
production path overrides with an Ollama / LiteLLM call. The default
stub returns ``[query]`` so importing this module without a network
never raises.

Rewriter LLM pinning (ADR-035, ADR-047):

- Primary tier: L2 ``kimi-k2.6-cloud`` (Ollama Cloud).
- L1 fallback: ``qwen3:8b`` (local Ollama).
- L3 disabled by default; explicit override via
  ``LAB_RAG_QUERY_REWRITE_TIER=L3``.

The rewriter model SHA + prompt SHA + temperature are returned in
:attr:`RewriteResult.meta` so the retrieval trace can record them
(per ADR-034 prompt registry).
"""

from __future__ import annotations

import hashlib
import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from lab.rag import RRF_K

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Mode enum + defaults
# ---------------------------------------------------------------------------


RewriteMode = Literal["raw", "hyde", "multi_query"]

#: Recognized modes for the ``LAB_RAG_QUERY_REWRITE_MODE`` env flag.
SUPPORTED_MODES: tuple[RewriteMode, ...] = ("raw", "hyde", "multi_query")

#: Modes **certified for production selection**. The ADR-047 value gate
#: (EXP-057, CF-03) has NOT run yet — the box GPU is scheduled compute — so no
#: rewrite mode is certified. Until EXP-057 publishes a pass verdict, ONLY
#: ``raw`` is certified; :func:`make_rewriter` **refuses** to select any other
#: mode on the production path (a disabled-but-still-callable flag is not
#: "turned off"). The rewrite classes stay fully constructable so the EXP-057
#: measurement driver can exercise them via ``allow_uncertified=True`` — the
#: only sanctioned way to instantiate an uncertified mode. When a mode is later
#: certified, add it here (a one-line change) and update ADR-047 §Status.
CERTIFIED_MODES: frozenset[RewriteMode] = frozenset({"raw"})

#: Recorded kill-reason stamped on every refusal + on the provenance of any
#: :class:`RewriteResult` produced by an uncertified mode, so a later reader
#: knows exactly why a non-``raw`` result must not be trusted as a production
#: retrieval improvement.
UNCERTIFIED_KILL_REASON = "pending EXP-057 certification (CF-03)"


def uncertified_modes() -> tuple[RewriteMode, ...]:
    """Modes recognized but not yet certified for production selection."""
    return tuple(m for m in SUPPORTED_MODES if m not in CERTIFIED_MODES)


class RewriterModeNotCertified(RuntimeError):
    """Raised by :func:`make_rewriter` when an uncertified mode is selected.

    The production path (env flag / explicit ``mode=``) hits this refusal for
    every non-``raw`` mode until EXP-057 certifies one. An EXP-057 measurement
    driver — the only sanctioned caller of an uncertified mode — passes
    ``allow_uncertified=True`` to opt in explicitly.
    """

    def __init__(self, mode: str, reason: str = UNCERTIFIED_KILL_REASON) -> None:
        self.mode = mode
        self.reason = reason
        super().__init__(
            f"query-rewrite mode {mode!r} is not certified for production "
            f"selection: {reason}. Certified modes: {sorted(CERTIFIED_MODES)}. "
            f"Pass allow_uncertified=True only from an EXP-057 measurement driver."
        )


#: Default number of multi-query reformulations (rewriter returns N+1
#: strings — the original plus N alternates). Matches ADR-047 §2.
DEFAULT_N_REFORMULATIONS = 4

#: HyDE-side: temperature for the hypothetical-answer generation. The
#: HyDE paper uses temp=0 / greedy decoding; the lab follows the same
#: recipe so the cache key is stable.
HYDE_TEMPERATURE = 0.0

#: Multi-query temperature — a small amount of stochasticity helps the
#: N reformulations cover different phrasings (lab Phase-12 finding).
MQE_TEMPERATURE = 0.2

#: Hard caps so a runaway rewriter cannot blow the embedder context.
MAX_HYDE_CHARS = 2000
MAX_REFORMULATION_CHARS = 300
MIN_REFORMULATION_CHARS = 4


# ---------------------------------------------------------------------------
# Rewriter LLM tier resolution
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RewriterModelPin:
    """Identifies the rewriter LLM + the prompt set used for a rewrite.

    Recorded into :attr:`RewriteResult.meta` so the retrieval trace can
    detect drift across runs (ADR-034 prompt registry version pin).
    """

    tier: Literal["L1", "L2", "L3"]
    model: str
    prompt_sha: str
    temperature: float


def _resolve_rewriter_model(*, override: str | None = None) -> RewriterModelPin:
    """Pick the rewriter (tier, model) pair given the env flags.

    Resolution order (matches ADR-047 §3):

    1. Explicit ``override`` argument (test-only).
    2. ``LAB_RAG_QUERY_REWRITE_MODEL`` env var (operator pin).
    3. Tier flag: ``LAB_RAG_QUERY_REWRITE_TIER`` ∈ ``{L1, L2, L3}``.
       Default: ``L2``.

    Does **not** validate that the model is actually reachable — that
    check belongs at call time (and falls back to ``raw`` mode on
    failure rather than raising).
    """
    if override:
        return RewriterModelPin(
            tier="L1",
            model=override,
            prompt_sha="",
            temperature=0.0,
        )
    env_model = os.environ.get("LAB_RAG_QUERY_REWRITE_MODEL", "").strip()
    if env_model:
        return RewriterModelPin(
            tier="L1",
            model=env_model,
            prompt_sha="",
            temperature=0.0,
        )
    tier = os.environ.get("LAB_RAG_QUERY_REWRITE_TIER", "L2").upper().strip()
    if tier == "L1":
        return RewriterModelPin(tier="L1", model="qwen3:8b", prompt_sha="", temperature=0.0)
    if tier == "L3":
        # Explicit opt-in only; we still pin a concrete model so the
        # trace is reproducible.
        return RewriterModelPin(
            tier="L3",
            model="claude-3-5-sonnet-20240620",
            prompt_sha="",
            temperature=0.0,
        )
    # Default: L2.
    return RewriterModelPin(
        tier="L2",
        model="kimi-k2.6-cloud",
        prompt_sha="",
        temperature=0.0,
    )


def _sha8(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


# ---------------------------------------------------------------------------
# Prompts (pinned + sha'd into RewriterModelPin)
# ---------------------------------------------------------------------------


HYDE_SYSTEM_PROMPT = (
    "You are a domain expert writing reference documentation. Given the "
    "user's query, write the passage from the documentation that would "
    "answer it. Write 2-4 sentences in declarative form, using the precise "
    "vocabulary the documentation itself would use. Do not hedge, do not "
    "explain that this is hypothetical, do not include preamble. Output "
    "only the passage."
)

HYDE_USER_PROMPT_TEMPLATE = "Query:\n{query}\n\nReference passage:"

#: For the multi_query path, reuse the prompt established by
#: :mod:`lab.rag.expand`. This module imports lazily inside the
#: implementation to avoid hard-coding the prompt text in two places.

MULTI_QUERY_INSTRUCTION = (
    "Generate {n} alternate phrasings of the user's query, one per line. "
    "Each phrasing must mean the same thing as the original but use "
    "different vocabulary or sentence structure. No numbering. No "
    "commentary. No quotation marks."
)


# ---------------------------------------------------------------------------
# RewriteResult — what each rewriter returns
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class RewriteResult:
    """Output of :meth:`QueryRewriter.rewrite`.

    ``queries`` is the list of strings to embed + search. Always non-empty
    — on failure the rewriter degrades to ``[original_query]``.
    ``meta`` carries provenance: rewriter model pin, prompt sha, the
    original query, and the mode used. The retrieval trace pulls these
    into its ``query_rewrite_meta`` block (ADR-034).
    """

    queries: list[str]
    mode: RewriteMode
    original_query: str
    model_pin: RewriterModelPin
    failed: bool = False
    fail_reason: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Stamp certification provenance so downstream context evidence records
        # whether the rewrite came from a production-certified mode (CF-04).
        # Preserves the mode/prompt/model provenance already carried in
        # ``model_pin`` for the day a mode IS certified.
        certified = self.mode in CERTIFIED_MODES
        self.extra.setdefault("mode_certified", certified)
        if not certified:
            self.extra.setdefault("kill_reason", UNCERTIFIED_KILL_REASON)


# ---------------------------------------------------------------------------
# Pluggable LLM call site — stubbed by default
# ---------------------------------------------------------------------------


class RewriterLLM(Protocol):
    """The minimal LLM interface QueryRewriter needs.

    Production: an Ollama / LiteLLM client wrapper.
    Tests: a stub that returns a canned string per (system, user) pair.

    Returning ``""`` is the documented failure signal — the rewriter
    then degrades to ``[original_query]``.
    """

    def __call__(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> str: ...


def _default_rewriter_llm(
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
) -> str:
    """Default LLM stub: returns ``""`` so the rewriter degrades.

    The production path overrides this by passing a real ``llm=``
    callable to the rewriter constructor. Keeping this as the default
    means importing :mod:`lab.rag.query_rewrite` never opens a network
    socket — safe for test runs, doc builds, and CI lint passes.

    See ADR-047 §"LLM call sites are stubbed" for the rationale.
    """
    del model, system_prompt, user_prompt, temperature, max_tokens
    return ""


# ---------------------------------------------------------------------------
# QueryRewriter ABC + the three implementations
# ---------------------------------------------------------------------------


class QueryRewriter(ABC):
    """Abstract pre-retrieval query transformer.

    Subclasses implement :meth:`rewrite`. The retrieval pipeline calls
    :meth:`rewrite` exactly once per top-level query and then fans out
    the returned list across :func:`lab.rag.index.hybrid_query` (or
    :func:`rerank_query`).

    Invariants:

    - :meth:`rewrite` MUST NOT raise. On LLM failure return a
      :class:`RewriteResult` with ``queries=[query]`` and
      ``failed=True``.
    - The returned ``queries`` list is non-empty.
    - The rewriter is stateless — safe to share across threads.
    """

    mode: RewriteMode

    def __init__(
        self,
        *,
        llm: RewriterLLM | None = None,
        model_pin: RewriterModelPin | None = None,
    ) -> None:
        self._llm: RewriterLLM = llm or _default_rewriter_llm
        self._model_pin = model_pin or _resolve_rewriter_model()

    @abstractmethod
    def rewrite(self, query: str) -> RewriteResult: ...


class RawRewriter(QueryRewriter):
    """No-op rewriter — returns the raw query unchanged.

    Used as the control arm in EXP-057 and as a unit-test fixture.
    """

    mode: RewriteMode = "raw"

    def rewrite(self, query: str) -> RewriteResult:
        return RewriteResult(
            queries=[query],
            mode="raw",
            original_query=query,
            model_pin=self._model_pin,
        )


class HyDERewriter(QueryRewriter):
    """Hypothetical Document Embeddings (Gao et al., 2022).

    One LLM call → one hypothetical answer string → that string is what
    the embedder embeds and what hybrid_query searches against. The raw
    query is **dropped on the dense head** (HyDE paper recipe) but the
    BM25 head still gets the raw query in the calling pipeline (lab
    choice — see ADR-047 §2).

    On failure (empty LLM response, exception, runaway-length output)
    the rewriter degrades to ``[query]`` and the calling pipeline falls
    back to raw-query retrieval.
    """

    mode: RewriteMode = "hyde"

    def __init__(
        self,
        *,
        llm: RewriterLLM | None = None,
        model_pin: RewriterModelPin | None = None,
        max_tokens: int = 256,
    ) -> None:
        super().__init__(llm=llm, model_pin=model_pin)
        self._max_tokens = max_tokens
        # Re-sign the model pin with the prompt sha (system + user template).
        self._model_pin = RewriterModelPin(
            tier=self._model_pin.tier,
            model=self._model_pin.model,
            prompt_sha=_sha8(HYDE_SYSTEM_PROMPT + HYDE_USER_PROMPT_TEMPLATE),
            temperature=HYDE_TEMPERATURE,
        )

    def rewrite(self, query: str) -> RewriteResult:
        q = (query or "").strip()
        if not q:
            return RewriteResult(
                queries=[query],
                mode="hyde",
                original_query=query,
                model_pin=self._model_pin,
                failed=True,
                fail_reason="empty_query",
            )
        try:
            raw = self._llm(
                model=self._model_pin.model,
                system_prompt=HYDE_SYSTEM_PROMPT,
                user_prompt=HYDE_USER_PROMPT_TEMPLATE.format(query=q),
                temperature=HYDE_TEMPERATURE,
                max_tokens=self._max_tokens,
            )
        except Exception as exc:
            logger.warning("HyDE rewriter LLM call failed: %s", exc)
            return RewriteResult(
                queries=[query],
                mode="hyde",
                original_query=query,
                model_pin=self._model_pin,
                failed=True,
                fail_reason=f"llm_exception:{type(exc).__name__}",
            )
        hypothetical = (raw or "").strip()
        if not hypothetical:
            return RewriteResult(
                queries=[query],
                mode="hyde",
                original_query=query,
                model_pin=self._model_pin,
                failed=True,
                fail_reason="empty_llm_response",
            )
        if len(hypothetical) > MAX_HYDE_CHARS:
            hypothetical = hypothetical[:MAX_HYDE_CHARS]
        # HyDE recipe: return the hypothetical answer as the sole query.
        # Caller may still pass the raw query to the BM25 head separately
        # — see ADR-047 §2.
        return RewriteResult(
            queries=[hypothetical],
            mode="hyde",
            original_query=query,
            model_pin=self._model_pin,
            extra={"hypothetical_chars": len(hypothetical)},
        )


class MultiQueryRewriter(QueryRewriter):
    """Multi-Query Expansion: N reformulations + the original.

    Delegates the actual phrasing-generation to the existing Phase-12
    :func:`lab.rag.expand.multi_query` plumbing (same prompt, same
    cleaning rules, same Ollama path) — wrapping it here makes the
    interface uniform with HyDE so the retrieval pipeline can swap
    strategies behind one flag.

    Returns N+1 strings: ``[original_query, alt_1, alt_2, …, alt_N]``,
    deduped case-insensitively. On LLM failure: returns ``[query]``
    and ``failed=True``.
    """

    mode: RewriteMode = "multi_query"

    def __init__(
        self,
        *,
        llm: RewriterLLM | None = None,
        model_pin: RewriterModelPin | None = None,
        n: int = DEFAULT_N_REFORMULATIONS,
        max_tokens: int = 256,
    ) -> None:
        super().__init__(llm=llm, model_pin=model_pin)
        self._n = max(0, int(n))
        self._max_tokens = max_tokens
        instruction = MULTI_QUERY_INSTRUCTION.format(n=self._n)
        self._instruction = instruction
        self._model_pin = RewriterModelPin(
            tier=self._model_pin.tier,
            model=self._model_pin.model,
            prompt_sha=_sha8(instruction),
            temperature=MQE_TEMPERATURE,
        )

    def rewrite(self, query: str) -> RewriteResult:
        q = (query or "").strip()
        if not q or self._n == 0:
            return RewriteResult(
                queries=[query],
                mode="multi_query",
                original_query=query,
                model_pin=self._model_pin,
                failed=not bool(q),
                fail_reason="empty_query" if not q else None,
            )
        try:
            raw = self._llm(
                model=self._model_pin.model,
                system_prompt=self._instruction,
                user_prompt=q,
                temperature=MQE_TEMPERATURE,
                max_tokens=self._max_tokens,
            )
        except Exception as exc:
            logger.warning("multi_query rewriter LLM call failed: %s", exc)
            return RewriteResult(
                queries=[query],
                mode="multi_query",
                original_query=query,
                model_pin=self._model_pin,
                failed=True,
                fail_reason=f"llm_exception:{type(exc).__name__}",
            )
        alternates = _parse_reformulations(raw, n_max=self._n)
        if not alternates:
            return RewriteResult(
                queries=[query],
                mode="multi_query",
                original_query=query,
                model_pin=self._model_pin,
                failed=True,
                fail_reason="no_usable_reformulations",
            )
        queries = _dedupe_keep_original(query, alternates)
        return RewriteResult(
            queries=queries,
            mode="multi_query",
            original_query=query,
            model_pin=self._model_pin,
            extra={"n_reformulations_returned": len(queries) - 1},
        )


# ---------------------------------------------------------------------------
# Reformulation parsing helpers (mirrors lab.rag.expand for compatibility)
# ---------------------------------------------------------------------------


def _parse_reformulations(raw_text: str, *, n_max: int) -> list[str]:
    """Parse the multi-query LLM output into deduped strings.

    Mirrors :func:`lab.rag.expand._parse_phrasings` in shape so the two
    paths can be unified later. Kept inline here so this module is
    importable without pulling in :mod:`lab.rag.expand`'s Ollama client
    dependency at import time.
    """
    if not raw_text:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for line in raw_text.splitlines():
        cleaned = _clean_reformulation(line)
        if cleaned is None:
            continue
        norm = cleaned.lower()
        if norm in seen:
            continue
        seen.add(norm)
        out.append(cleaned)
        if len(out) >= n_max:
            break
    return out


def _clean_reformulation(raw: str) -> str | None:
    s = (raw or "").strip()
    if not s:
        return None
    # Strip common leading noise: "1.", "1)", "(1)", "- ", "* ", "• "
    while s and (s[0].isdigit() or s[0] in "()[].-*•"):
        # Trim a single chunk of leading punctuation/number.
        cut = 0
        for ch in s:
            if ch.isdigit() or ch in "()[].:-*•" or ch.isspace():
                cut += 1
            else:
                break
        if cut == 0:
            break
        s = s[cut:].strip()
        if s and s[0] in "()[].-*•":
            s = s[1:].strip()
        else:
            break
    # Unwrap surrounding quotes.
    if len(s) >= 2 and s[0] == s[-1] and s[0] in {'"', "'", "`"}:
        s = s[1:-1].strip()
    # Must contain at least one ASCII letter.
    if not any(c.isalpha() for c in s):
        return None
    s = " ".join(s.split())
    if len(s) < MIN_REFORMULATION_CHARS:
        return None
    if len(s) > MAX_REFORMULATION_CHARS:
        return None
    return s


def _dedupe_keep_original(original: str, alternates: list[str]) -> list[str]:
    """``[original] + dedup(alternates)``; case-insensitive."""
    seen: set[str] = {original.strip().lower()}
    out: list[str] = [original]
    for a in alternates:
        norm = a.strip().lower()
        if norm in seen:
            continue
        seen.add(norm)
        out.append(a)
    return out


# ---------------------------------------------------------------------------
# RRF fuse — shared candidate-list dedup-and-fuse
# ---------------------------------------------------------------------------


class _RankedChunk(Protocol):
    """Minimal duck-type for the chunk objects ``hybrid_query`` returns.

    Only requires a ``chunk_id`` attribute. The full hit object
    (text, score, source, etc.) is preserved on the way through.
    """

    chunk_id: str


def dedupe_and_fuse(
    retrievals: list[list[_RankedChunk]],
    *,
    k_const: int = RRF_K,
    top_k: int | None = None,
) -> list[_RankedChunk]:
    """Reciprocal Rank Fusion across N retrieval lists.

    Each input list is a rank-ordered set of chunks (most-relevant first).
    For each chunk appearing in any list, score = Σ 1/(k_const + rank_i).
    Output is the deduped chunks sorted by descending fused score.

    Implementation notes:

    - ``k_const`` defaults to the lab's :data:`lab.rag.RRF_K` = 60
      (Cormack et al. 2009 recommendation; reused across the lab.rag
      stack so multi_query_retrieve, rewritten_query, and the existing
      hybrid fuser all share the same constant). See ADR-047 §"RRF k
      constant choice".
    - Tie-breaking: stable Python sort — ties resolve in the order
      chunks first appeared, which keeps the fuse deterministic
      across runs for fixed inputs.
    - For each ``chunk_id`` the **first** occurrence's object is kept
      (its text/score/metadata are preserved). Later occurrences only
      contribute their rank to the fused score.

    Returns the full fused list when ``top_k=None``, else the top
    ``top_k`` entries.
    """
    if not retrievals:
        return []
    fused_scores: dict[str, float] = {}
    first_seen: dict[str, _RankedChunk] = {}
    first_order: list[str] = []
    for ranked_list in retrievals:
        for rank, chunk in enumerate(ranked_list, start=1):
            cid = chunk.chunk_id
            score_contrib = 1.0 / (k_const + rank)
            fused_scores[cid] = fused_scores.get(cid, 0.0) + score_contrib
            if cid not in first_seen:
                first_seen[cid] = chunk
                first_order.append(cid)
    # Stable order: higher fused score first; among ties, first-seen first.
    rank_map = {cid: i for i, cid in enumerate(first_order)}
    fused_sorted = sorted(
        fused_scores.items(),
        key=lambda kv: (-kv[1], rank_map[kv[0]]),
    )
    out = [first_seen[cid] for cid, _ in fused_sorted]
    if top_k is not None:
        out = out[: max(0, int(top_k))]
    return out


# ---------------------------------------------------------------------------
# Factory — pick the rewriter from an env flag / arg
# ---------------------------------------------------------------------------


def make_rewriter(
    mode: RewriteMode | str | None = None,
    *,
    llm: RewriterLLM | None = None,
    n_reformulations: int = DEFAULT_N_REFORMULATIONS,
    allow_uncertified: bool = False,
) -> QueryRewriter:
    """Pick the rewriter implementation by ``mode``.

    ``mode`` resolution:

    - Explicit arg wins.
    - Else ``LAB_RAG_QUERY_REWRITE_MODE`` env var.
    - Else ``"raw"`` (the no-op).

    Unknown values fall back to ``"raw"`` with a warning — we never fall through
    silently to a raw retrieval for a *misspelled* env var (that would mask a
    typo), but an unknown string is not a deliberate opt-in, so raw is the safe
    landing.

    **Certification gate (CF-04).** A *recognized* non-``raw`` mode is refused
    with :class:`RewriterModeNotCertified` until EXP-057 (CF-03) certifies it —
    selecting ``hyde``/``multi_query`` in production is a hard error, not a
    silent degrade-to-raw, so an operator who thinks they turned rewriting on
    finds out immediately that it is not certified. The only sanctioned way to
    instantiate an uncertified mode is ``allow_uncertified=True`` from an
    EXP-057 measurement driver; ``raw`` never needs the flag and stays
    fail-closed.
    """
    selected = (mode or os.environ.get("LAB_RAG_QUERY_REWRITE_MODE", "raw")).strip().lower()
    if selected not in SUPPORTED_MODES:
        logger.warning(
            "Unknown query-rewrite mode %r; falling back to 'raw'. Supported: %s",
            selected,
            SUPPORTED_MODES,
        )
        selected = "raw"
    if selected not in CERTIFIED_MODES and not allow_uncertified:
        # Refuse — a disabled-but-callable flag is not "off" (CF-04). Log the
        # kill-reason so the refusal is legible in retrieval traces.
        logger.warning(
            "Refusing uncertified query-rewrite mode %r: %s",
            selected,
            UNCERTIFIED_KILL_REASON,
        )
        raise RewriterModeNotCertified(selected)
    if selected == "hyde":
        return HyDERewriter(llm=llm)
    if selected == "multi_query":
        return MultiQueryRewriter(llm=llm, n=n_reformulations)
    return RawRewriter(llm=llm)


__all__ = [
    "CERTIFIED_MODES",
    "DEFAULT_N_REFORMULATIONS",
    "HYDE_SYSTEM_PROMPT",
    "HYDE_TEMPERATURE",
    "HYDE_USER_PROMPT_TEMPLATE",
    "MAX_HYDE_CHARS",
    "MAX_REFORMULATION_CHARS",
    "MIN_REFORMULATION_CHARS",
    "MQE_TEMPERATURE",
    "MULTI_QUERY_INSTRUCTION",
    "SUPPORTED_MODES",
    "UNCERTIFIED_KILL_REASON",
    "HyDERewriter",
    "MultiQueryRewriter",
    "QueryRewriter",
    "RawRewriter",
    "RewriteMode",
    "RewriteResult",
    "RewriterLLM",
    "RewriterModeNotCertified",
    "RewriterModelPin",
    "dedupe_and_fuse",
    "make_rewriter",
    "uncertified_modes",
]
