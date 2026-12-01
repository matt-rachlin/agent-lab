"""PaCoST contamination harness — paired orig/perturbed eval.

Operationalizes the 2026-06-17 amendment to ADR-004: any FT EXP whose
eval suite may overlap training mix MUST run a paired orig/perturbed
probe at n>=100 stratified by category (PaCoST EMNLP'24).

This is the *harness*, not its dispatch. It exposes:

  * :class:`PerturbStrategy` — enum of perturbation kinds.
  * :func:`perturb_item` — single-item perturbation dispatch.
  * :func:`pacost` — paired bootstrap test on score deltas.
  * :func:`run_pacost` — orchestrator: load suite, sample stratified,
    perturb, score both arms, run PaCoST.

A pre-existing per-domain twin builder lives at
``scripts/bfcl_perturbed_twin.py`` (deterministic function/parameter
renaming for BFCL). This module generalizes the paired-bootstrap test
and adds suite-agnostic strategies (synonym swap, LLM paraphrase,
sentence reorder, code-symbol rename). The BFCL script remains the
domain-specific implementation; this is the cross-suite version.

Methodology refs:

  * Xu et al. 2024 (MMLU-CF) — perturbed twin framing.
  * Dong et al. 2024 (PaCoST, EMNLP'24) — paired confidence-of-significance
    test on score deltas.
  * Sainz et al. 2023 (data contamination quiz) — practical stratification
    sample-size guidance.
"""

from __future__ import annotations

import enum
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import numpy as np

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Strategy enum
# ---------------------------------------------------------------------------


class PerturbStrategy(enum.StrEnum):
    """Supported perturbation kinds.

    * ``SYNONYM`` — deterministic word-level synonym substitution over a
      small built-in lexicon. No model in the loop; fully reproducible.
      Recommended for smoke tests.
    * ``PARAPHRASE_LLM`` — single-pass LLM paraphrase via the lab
      LiteLLM proxy. Falls back to ``SYNONYM`` when the proxy is
      unreachable so the harness still runs.
    * ``REORDER`` — split on sentence boundaries and shuffle deterministically.
      Same set of sentences; different surface order.
    * ``CODE_RENAME`` — rename identifiers in code-like content (variables,
      functions). Uses ``\\b<name>\\b`` regex substitution; same idea as
      ``scripts/bfcl_perturbed_twin.py`` but suite-agnostic.
    """

    SYNONYM = "synonym"
    PARAPHRASE_LLM = "paraphrase_llm"
    REORDER = "reorder"
    CODE_RENAME = "code_rename"


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PaCoSTResult:
    """Outcome of one paired contamination test.

    * ``drop_in_accuracy`` — mean(orig) - mean(perturbed). Positive means
      the original arm scored higher; that is the contamination signal.
    * ``ci_lower`` / ``ci_upper`` — bootstrap CI on the paired delta at
      ``1 - alpha`` coverage.
    * ``contaminated`` — True iff ``ci_lower > 0`` at the configured alpha,
      i.e. the original arm is significantly better than the perturbed
      arm even after bootstrap.
    * ``n_pairs`` — number of (orig, perturbed) score pairs entering the
      test.
    """

    drop_in_accuracy: float
    ci_lower: float
    ci_upper: float
    contaminated: bool
    n_pairs: int
    alpha: float
    stratify_by: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "drop_in_accuracy": self.drop_in_accuracy,
            "ci_lower": self.ci_lower,
            "ci_upper": self.ci_upper,
            "contaminated": self.contaminated,
            "n_pairs": self.n_pairs,
            "alpha": self.alpha,
            "stratify_by": self.stratify_by,
        }

    @property
    def certifiable(self) -> bool:
        """True iff this probe is strong enough to gate an FT-adjacent promotion:
        a clean (non-contaminated) result over n>=100 stratified paired items
        (ADR-004 amendment; TS-04)."""
        return (
            not self.contaminated
            and self.n_pairs >= CERTIFIED_MIN_N
            and self.stratify_by is not None
        )


# TS-04: the ADR-004 amendment floor. A contamination probe may gate an
# FT-adjacent promotion to `verified`/`finding` ONLY when it ran clean over at
# least this many *stratified* paired items.
CERTIFIED_MIN_N = 100


class ContaminationCertificationError(ValueError):
    """A contamination probe was requested in certified mode but does not meet
    the ADR-004 amendment floor (n>=100, stratified, >=100 returned pairs)."""


def assert_certifiable_probe(
    *,
    n: int,
    stratify_by: str | None,
    n_pairs: int | None = None,
) -> None:
    """Fail closed unless a probe configuration/outcome can gate certification.

    Refuses ``n < CERTIFIED_MIN_N``, ``stratify_by is None``, or (when the
    realized pair count is known) fewer than ``CERTIFIED_MIN_N`` returned pairs.
    Raises :class:`ContaminationCertificationError`. Used by the CLI's certified
    mode and by the promotion gate (TS-04) over stored contamination evidence.
    """
    problems: list[str] = []
    if n < CERTIFIED_MIN_N:
        problems.append(f"requested n={n} is below the n>={CERTIFIED_MIN_N} floor")
    if stratify_by is None:
        problems.append("stratify_by is None (certified probes must stratify, e.g. by category)")
    if n_pairs is not None and n_pairs < CERTIFIED_MIN_N:
        problems.append(f"only {n_pairs} paired items returned (< {CERTIFIED_MIN_N})")
    if problems:
        raise ContaminationCertificationError(
            "contamination probe is not certifiable: " + "; ".join(problems)
        )


# ---------------------------------------------------------------------------
# Synonym lexicon — small, deterministic, no external resources.
# ---------------------------------------------------------------------------

# Bidirectional substitution: at perturb time we map each occurrence to
# the *other* spelling of the same concept. The lexicon below is
# intentionally narrow; the harness is not a paraphraser, it is a
# detector — even a tiny lexicon is enough to expose verbatim memorization.
_SYNONYM_PAIRS: tuple[tuple[str, str], ...] = (
    ("big", "large"),
    ("small", "tiny"),
    ("fast", "quick"),
    ("slow", "sluggish"),
    ("car", "vehicle"),
    ("house", "dwelling"),
    ("buy", "purchase"),
    ("sell", "vend"),
    ("start", "begin"),
    ("end", "finish"),
    ("help", "assist"),
    ("show", "display"),
    ("make", "create"),
    ("get", "obtain"),
    ("find", "locate"),
    ("use", "utilize"),
    ("about", "regarding"),
    ("often", "frequently"),
    ("sometimes", "occasionally"),
    ("happy", "glad"),
    ("sad", "unhappy"),
)
_SYNONYM_MAP: dict[str, str] = {}
for _a, _b in _SYNONYM_PAIRS:
    _SYNONYM_MAP[_a] = _b
    _SYNONYM_MAP[_b] = _a


# ---------------------------------------------------------------------------
# Perturbation strategies
# ---------------------------------------------------------------------------


def _perturb_synonym(text: str) -> str:
    """Case-preserving whole-word substitution via the built-in lexicon."""

    def _swap(match: re.Match[str]) -> str:
        token = match.group(0)
        lower = token.lower()
        if lower in _SYNONYM_MAP:
            new = _SYNONYM_MAP[lower]
            if token.istitle():
                return new.title()
            if token.isupper():
                return new.upper()
            return new
        return token

    return re.sub(r"\b\w+\b", _swap, text)


def _split_sentences(text: str) -> list[str]:
    """Naive sentence split that preserves trailing punctuation.

    Avoids pulling in NLTK / spaCy — those are heavyweight for a
    contamination probe whose only requirement is "different order of
    the same sentences".
    """
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p]


def _perturb_reorder(text: str, *, seed: int) -> str:
    sentences = _split_sentences(text)
    if len(sentences) < 2:
        return text
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(sentences))
    # Keep permuting until we get a non-identity permutation when possible.
    if (order == np.arange(len(sentences))).all() and len(sentences) > 1:
        order = np.roll(order, 1)
    return " ".join(sentences[i] for i in order)


_CODE_IDENTIFIER = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
_CODE_KEYWORDS = frozenset(
    {
        "if",
        "else",
        "elif",
        "for",
        "while",
        "return",
        "def",
        "class",
        "import",
        "from",
        "as",
        "with",
        "in",
        "is",
        "not",
        "and",
        "or",
        "True",
        "False",
        "None",
        "lambda",
        "yield",
        "pass",
        "break",
        "continue",
        "try",
        "except",
        "finally",
        "raise",
        "global",
        "nonlocal",
        "assert",
        "async",
        "await",
        "self",
        "cls",
        "int",
        "str",
        "float",
        "bool",
        "list",
        "dict",
        "tuple",
        "set",
    }
)


def _perturb_code_rename(text: str, *, seed: int) -> str:
    rng = np.random.default_rng(seed)
    identifiers = sorted({m for m in _CODE_IDENTIFIER.findall(text) if m not in _CODE_KEYWORDS})
    if not identifiers:
        return text
    rename: dict[str, str] = {}
    # Hash-bucket suffix per identifier so output stays deterministic per seed.
    suffix_alphabet = "abcdefghijklmnopqrstuvwxyz"
    for ident in identifiers:
        suffix = "".join(suffix_alphabet[i] for i in rng.integers(0, len(suffix_alphabet), size=5))
        rename[ident] = f"x_{suffix}"

    def _swap(match: re.Match[str]) -> str:
        token = match.group(0)
        return rename.get(token, token)

    return _CODE_IDENTIFIER.sub(_swap, text)


# LLM paraphrase — soft dependency. Imported lazily so the synonym /
# reorder / code-rename strategies never trigger a network call.

ParaphraserFn = Callable[[str], str]


def _default_llm_paraphraser(text: str) -> str:
    """Single-pass paraphrase via the lab LiteLLM proxy.

    Soft-degrade: any error (httpx connection failure, non-2xx, missing
    settings) yields a synonym fallback so the harness still runs in
    offline / smoke contexts.
    """
    try:
        from lab.core.llm import call_litellm_chat
        from lab.core.settings import get_settings

        settings = get_settings()
        key_path = settings.services_root / "litellm-master-key"
        key = key_path.read_text().strip() if key_path.exists() else ""
        messages = [
            {
                "role": "system",
                "content": (
                    "You paraphrase the user message into a semantically "
                    "equivalent sentence in different words. Output the "
                    "paraphrase only — no preamble, no quotes, no commentary."
                ),
            },
            {"role": "user", "content": text},
        ]
        resp, _ = call_litellm_chat(
            settings=settings,
            litellm_key=key,
            model="glm-5.1-cloud",
            messages=messages,
            temperature=0.7,
            max_tokens=512,
            timeout=30,
        )
        choice = (resp.get("choices") or [{}])[0]
        msg = (choice or {}).get("message") or {}
        out = (msg.get("content") or "").strip()
        if out:
            return out
    except Exception:  # noqa: S110 — soft-degrade by design
        # Any failure path falls through to the synonym fallback so the
        # harness still runs in offline / smoke contexts.
        pass
    return _perturb_synonym(text)


# ---------------------------------------------------------------------------
# Public: perturb_item
# ---------------------------------------------------------------------------


def perturb_item(
    item: dict[str, Any],
    strategy: PerturbStrategy,
    *,
    seed: int = 0,
    paraphraser: ParaphraserFn | None = None,
    field: str = "input",
) -> dict[str, Any]:
    """Return a perturbed twin of ``item``.

    ``item`` is treated as a flat dict whose ``field`` key carries the
    text to perturb (default ``"input"`` to match ``lab.tasks.registry.Task``).
    Unknown keys pass through unchanged.

    ``paraphraser`` is an optional dependency-injected LLM callable for
    ``PARAPHRASE_LLM``; defaults to :func:`_default_llm_paraphraser`.
    Tests pass a mock to avoid the network.
    """
    if field not in item:
        raise KeyError(f"item missing perturb field {field!r}")
    text = str(item[field])

    if strategy is PerturbStrategy.SYNONYM:
        perturbed = _perturb_synonym(text)
    elif strategy is PerturbStrategy.REORDER:
        perturbed = _perturb_reorder(text, seed=seed)
    elif strategy is PerturbStrategy.CODE_RENAME:
        perturbed = _perturb_code_rename(text, seed=seed)
    elif strategy is PerturbStrategy.PARAPHRASE_LLM:
        fn = paraphraser or _default_llm_paraphraser
        perturbed = fn(text)
    else:  # pragma: no cover — enum is closed
        raise ValueError(f"unknown strategy {strategy!r}")

    twin = dict(item)
    twin[field] = perturbed
    twin.setdefault("_orig", text)
    twin["_perturb_strategy"] = strategy.value
    return twin


# ---------------------------------------------------------------------------
# Public: pacost paired bootstrap test
# ---------------------------------------------------------------------------


def pacost(
    orig_scores: Iterable[float],
    perturbed_scores: Iterable[float],
    *,
    alpha: float = 0.05,
    n_resamples: int = 5_000,
    seed: int = 0,
) -> PaCoSTResult:
    """Paired bootstrap test on score deltas.

    Null hypothesis: mean(orig) == mean(perturbed). We resample with
    replacement over the PAIRED deltas (orig_i - perturbed_i) so the
    test stays paired (PaCoST EMNLP'24).

    Flags ``contaminated=True`` when the lower CI bound on the delta is
    strictly above 0 — i.e. the original arm scored measurably better
    than its perturbed twin even after bootstrap. Two-sided CI at
    ``1 - alpha``.

    Reproducibility: uses ``numpy.random.default_rng(seed)`` exclusively.
    """
    orig_arr = np.asarray(list(orig_scores), dtype=float)
    pert_arr = np.asarray(list(perturbed_scores), dtype=float)
    if orig_arr.shape != pert_arr.shape:
        raise ValueError(
            f"orig and perturbed score arrays differ in shape: {orig_arr.shape} vs {pert_arr.shape}"
        )
    n = orig_arr.size
    if n == 0:
        raise ValueError("pacost requires at least one paired observation")

    deltas = orig_arr - pert_arr
    point = float(deltas.mean())

    rng = np.random.default_rng(seed)
    # Vectorized bootstrap: (n_resamples, n) index matrix.
    idx = rng.integers(0, n, size=(n_resamples, n))
    boot_means = deltas[idx].mean(axis=1)
    lo = float(np.quantile(boot_means, alpha / 2.0))
    hi = float(np.quantile(boot_means, 1.0 - alpha / 2.0))

    return PaCoSTResult(
        drop_in_accuracy=point,
        ci_lower=lo,
        ci_upper=hi,
        contaminated=lo > 0.0,
        n_pairs=n,
        alpha=alpha,
    )


# ---------------------------------------------------------------------------
# Public: run_pacost orchestrator
# ---------------------------------------------------------------------------


ScorerFn = Callable[[dict[str, Any], str], float]
"""(item, model) -> score in [0, 1]. Implementations call the model and
compare to the item's gold; the harness is agnostic to which scorer."""


def stratified_sample(
    items: list[dict[str, Any]],
    *,
    n: int,
    stratify_by: str | None,
    seed: int = 0,
) -> list[dict[str, Any]]:
    """Stratified sample of EXACTLY ``n`` items (or all available if fewer).

    Without ``stratify_by``: uniform sample (without replacement) of ``n``.
    With ``stratify_by``: allocate ``n`` PROPORTIONALLY across the unique values
    of ``item[stratify_by]`` (each stratum's target = ``n * |stratum| /
    |items|``), then top up to exactly ``n`` by the LARGEST-REMAINDER method,
    respecting each stratum's capacity. The per-stratum draw uses
    ``numpy.random.default_rng(seed)``.

    Audit correctness #18: the prior implementation gave every stratum
    ``floor(n / n_strata)`` items — it under-delivered ``n`` (dropped the
    remainder) and ignored stratum sizes (not proportional). If the strata
    together hold fewer than ``n`` items the function returns ALL of them and
    logs a warning (loud, not silent).

    Items whose stratum key is missing fall into a single ``"_unknown"``
    bucket so they still participate.
    """
    if n <= 0:
        raise ValueError("n must be positive")
    total = len(items)
    if n >= total:
        if n > total:
            _log.warning(
                "stratified_sample: requested n=%d but only %d items available — returning all %d",
                n,
                total,
                total,
            )
        return list(items)
    rng = np.random.default_rng(seed)
    if stratify_by is None:
        idx = rng.permutation(total)[:n]
        return [items[i] for i in idx]

    buckets: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        key = str(it.get(stratify_by, "_unknown"))
        buckets.setdefault(key, []).append(it)

    keys = sorted(buckets)
    sizes = {k: len(buckets[k]) for k in keys}
    # Proportional target per stratum, largest-remainder top-up to exactly n.
    ideal = {k: n * sizes[k] / total for k in keys}
    alloc = {k: min(int(ideal[k]), sizes[k]) for k in keys}  # floor, capacity-capped
    allocated = sum(alloc.values())
    # Distribute the leftover one at a time to the strata with the largest
    # fractional remainder that still have spare capacity (ties: bucket order).
    remaining = n - allocated
    while remaining > 0:
        candidates = [k for k in keys if alloc[k] < sizes[k]]
        if not candidates:
            break  # every stratum is exhausted; cannot reach n
        candidates.sort(key=lambda k: (-(ideal[k] - int(ideal[k])), k))
        alloc[candidates[0]] += 1
        remaining -= 1

    sampled: list[dict[str, Any]] = []
    for key in keys:
        bucket = buckets[key]
        take = alloc[key]
        if take <= 0:
            continue
        idx = rng.permutation(len(bucket))[:take]
        sampled.extend(bucket[i] for i in idx)

    if len(sampled) < n:
        _log.warning(
            "stratified_sample: requested n=%d but only %d items available across "
            "%d strata — returning all %d",
            n,
            len(sampled),
            len(keys),
            len(sampled),
        )
    return sampled


def _default_load_suite(eval_suite: str) -> list[dict[str, Any]]:
    """Load ``eval_suite`` from the lab tasks table.

    Returns a list of plain dicts (suite, slug, category, input,
    gold_answer, rubric payload). Tests inject a fixture instead of
    hitting Postgres.
    """
    from lab.tasks.registry import get_tasks

    rows = get_tasks(eval_suite)
    items: list[dict[str, Any]] = []
    for row in rows:
        payload = row.get("payload") or {}
        items.append(
            {
                "suite": row.get("suite"),
                "slug": row.get("slug"),
                "category": row.get("category"),
                "input": payload.get("input", ""),
                "gold_answer": payload.get("gold_answer"),
                "rubric": payload.get("rubric"),
            }
        )
    return items


def _default_scorer(item: dict[str, Any], model: str) -> float:
    """Generic exact-match scorer over the LiteLLM proxy.

    Soft-fallback: returns 0.0 on any error so a single broken cell does
    not poison the whole probe. The real harness lane wires
    suite-specific scorers (BFCL AST, JSON-schema, etc.) — this is the
    "no scorer provided" path for smoke / synonym / reorder strategies
    against simple gold strings.
    """
    from lab.core.llm import call_litellm_chat
    from lab.core.settings import get_settings

    settings = get_settings()
    key_path = settings.services_root / "litellm-master-key"
    key = key_path.read_text().strip() if key_path.exists() else ""
    try:
        resp, _ = call_litellm_chat(
            settings=settings,
            litellm_key=key,
            model=model,
            messages=[{"role": "user", "content": str(item.get("input", ""))}],
            temperature=0.0,
            max_tokens=256,
            timeout=60,
        )
    except Exception:
        return 0.0
    choice = (resp.get("choices") or [{}])[0]
    msg = (choice or {}).get("message") or {}
    text = (msg.get("content") or "").strip().lower()
    gold = str(item.get("gold_answer") or "").strip().lower()
    if not gold:
        return 0.0
    return 1.0 if gold in text else 0.0


def run_pacost(
    eval_suite: str,
    model: str,
    *,
    strategy: PerturbStrategy,
    n: int = 100,
    stratify_by: str | None = None,
    alpha: float = 0.05,
    seed: int = 0,
    certified: bool = False,
    loader: Callable[[str], list[dict[str, Any]]] | None = None,
    scorer: ScorerFn | None = None,
    paraphraser: ParaphraserFn | None = None,
) -> PaCoSTResult:
    """Orchestrate a contamination probe end-to-end.

    1. Load the suite (default: ``lab.tasks.registry.get_tasks``).
    2. Stratified-sample ``n`` items.
    3. Perturb each item with ``strategy``.
    4. Score both arms with ``scorer`` (default: exact-match via LiteLLM).
    5. Run :func:`pacost` over the paired scores.

    When ``certified=True`` the probe is FAIL-CLOSED to the ADR-004 amendment
    floor (TS-04): it refuses ``n < CERTIFIED_MIN_N``, ``stratify_by is None``,
    or fewer than ``CERTIFIED_MIN_N`` returned pairs, raising
    :class:`ContaminationCertificationError` rather than silently under-powering.

    All dependencies are injectable so tests can avoid the lab DB and the
    LiteLLM proxy. Returns a :class:`PaCoSTResult`.
    """
    if certified:
        # Config-time gate (n / stratification) before any model calls.
        assert_certifiable_probe(n=n, stratify_by=stratify_by)
    load = loader or _default_load_suite
    score = scorer or _default_scorer

    items = load(eval_suite)
    if not items:
        raise ValueError(f"eval suite {eval_suite!r} produced 0 items")
    sampled = stratified_sample(items, n=n, stratify_by=stratify_by, seed=seed)
    if certified:
        # Outcome-time gate: the suite may have returned fewer than n items.
        assert_certifiable_probe(n=n, stratify_by=stratify_by, n_pairs=len(sampled))

    orig_scores: list[float] = []
    pert_scores: list[float] = []
    for i, item in enumerate(sampled):
        twin = perturb_item(item, strategy, seed=seed + i, paraphraser=paraphraser)
        orig_scores.append(float(score(item, model)))
        pert_scores.append(float(score(twin, model)))

    result = pacost(orig_scores, pert_scores, alpha=alpha, seed=seed)
    return PaCoSTResult(
        drop_in_accuracy=result.drop_in_accuracy,
        ci_lower=result.ci_lower,
        ci_upper=result.ci_upper,
        contaminated=result.contaminated,
        n_pairs=result.n_pairs,
        alpha=result.alpha,
        stratify_by=stratify_by,
    )


__all__ = [
    "CERTIFIED_MIN_N",
    "ContaminationCertificationError",
    "PaCoSTResult",
    "ParaphraserFn",
    "PerturbStrategy",
    "ScorerFn",
    "assert_certifiable_probe",
    "pacost",
    "perturb_item",
    "run_pacost",
    "stratified_sample",
]
