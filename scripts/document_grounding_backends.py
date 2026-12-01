"""EXP-075 model-backed grounding backends (arms B and B').

Script-local module (NOT under ``packages/``) implementing the pluggable-backend
protocols defined in
``lab.platform.domain_verify.document_grounding`` — :class:`GroundingBackend`
and :class:`ContradictionBackend`.

IMPORTANT — torch containment: this module imports torch / transformers /
sentence-transformers and MUST run under the interp venv
(``/data/lab/code/.venv-interp/bin/python``). It is deliberately NOT imported by
any ``lab.platform`` package ``__init__`` — keep torch out of the gated core venv
(which has no torch). The driver imports the two factory functions directly from
this script path.

Two backends:

* :class:`MiniCheckBackend` (``name="minicheck_flan_t5_large"``) — arm B, the
  grounding-only production backend. ``score(claim, span)`` = MiniCheck's
  predicted support probability P(claim supported by span), using the cached
  ``lytang/MiniCheck-Flan-T5-Large`` (``model_name='flan-t5-large'`` in the
  ``minicheck`` package). Greedy / deterministic.

* :class:`MiniCheckPlusNLIBackend` (``name="minicheck_plus_nli"``) — arm B', the
  refute arm for H4. ``score()`` delegates to the SAME MiniCheck grounding path
  (so B' = B extended), and ``contradiction(claim, span)`` adds a small MNLI
  cross-encoder: P(contradiction) with premise=span, hypothesis=claim.

Both backends carry a small in-process cache keyed on (claim, span).
"""

from __future__ import annotations

import threading

# --- NLI model config -----------------------------------------------------

# cross-encoder/nli-deberta-v3-base outputs [contradiction, entailment, neutral].
# Verified against the model config's id2label at load time (do not assume the
# order — the module asserts CONTRADICTION_INDEX matches id2label).
NLI_MODEL_ID = "cross-encoder/nli-deberta-v3-base"
NLI_CONTRADICTION_LABEL = "contradiction"


def _pick_device() -> str:
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


# --- arm B: MiniCheck grounding -------------------------------------------


class MiniCheckBackend:
    """Grounding-only backend (EXP-075 arm B) via MiniCheck-Flan-T5-Large.

    ``score(claim, span)`` returns MiniCheck's predicted support probability
    P(the claim is supported by the span), clamped to [0, 1]. MiniCheck internally
    chunks the doc; the span is passed as the doc and the claim as the claim.
    Greedy / deterministic at fixed input (single eval-mode seq2seq forward pass
    reading the P("supported") token probability — no sampling)."""

    name = "minicheck_flan_t5_large"

    def __init__(self, minicheck_model: object | None = None) -> None:
        if minicheck_model is None:
            from minicheck.minicheck import MiniCheck

            minicheck_model = MiniCheck(model_name="flan-t5-large")
        self._mc = minicheck_model
        self._cache: dict[tuple[str, str], float] = {}

    def score(self, claim: str, span: str) -> float:
        key = (claim, span)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        # MiniCheck.score returns a 4-tuple:
        # (pred_labels, max_support_probs, used_chunks, support_prob_per_chunk).
        # We want the max-over-chunks support probability for pair 0.
        out = self._mc.score(docs=[span], claims=[claim])  # type: ignore[attr-defined]
        prob = float(out[1][0])
        val = max(0.0, min(1.0, prob))
        self._cache[key] = val
        return val


# --- arm B': MiniCheck grounding + small MNLI contradiction ---------------


class MiniCheckPlusNLIBackend:
    """Grounding + contradiction backend (EXP-075 arm B', the H4 refute arm).

    ``score()`` delegates to the SAME MiniCheck grounding path as arm B (B' is B
    extended — the grounding signal is byte-identical). ``contradiction(claim,
    span)`` runs a small MNLI cross-encoder with premise=span, hypothesis=claim
    and returns P(contradiction) — how strongly the span refutes the claim.
    Deterministic (eval-mode forward pass, argmax-free softmax read)."""

    name = "minicheck_plus_nli"

    def __init__(
        self,
        minicheck_backend: MiniCheckBackend | None = None,
        nli_model: object | None = None,
        contradiction_index: int | None = None,
    ) -> None:
        self._grounding = minicheck_backend or MiniCheckBackend()
        if nli_model is None:
            from sentence_transformers import CrossEncoder

            from lab.rag._hf_pins import model_revision

            nli_model = CrossEncoder(
                NLI_MODEL_ID, device=_pick_device(), revision=model_revision(NLI_MODEL_ID)
            )
        self._nli = nli_model
        if contradiction_index is None:
            id2label = {int(k): v for k, v in self._nli.model.config.id2label.items()}  # type: ignore[attr-defined]
            matches = [
                i for i, lab in id2label.items() if str(lab).lower() == NLI_CONTRADICTION_LABEL
            ]
            if not matches:
                raise RuntimeError(
                    f"{NLI_MODEL_ID} id2label has no '{NLI_CONTRADICTION_LABEL}' class: {id2label}"
                )
            contradiction_index = matches[0]
        self.contradiction_index = contradiction_index
        self._contra_cache: dict[tuple[str, str], float] = {}

    def score(self, claim: str, span: str) -> float:
        return self._grounding.score(claim, span)

    def contradiction(self, claim: str, span: str) -> float:
        key = (claim, span)
        cached = self._contra_cache.get(key)
        if cached is not None:
            return cached
        # premise = span, hypothesis = claim. apply_softmax → probabilities.
        probs = self._nli.predict([(span, claim)], apply_softmax=True)[0]  # type: ignore[attr-defined]
        val = float(probs[self.contradiction_index])
        val = max(0.0, min(1.0, val))
        self._contra_cache[key] = val
        return val


# --- EXP-075c: large NLI cross-encoder ensemble ---------------------------

# Ensemble of large DeBERTa NLI cross-encoders. Each config's id2label ordering
# DIFFERS (verified at load: MoritzLaurer {0:entailment,1:neutral,2:contradiction};
# cross-encoder/* {0:contradiction,1:entailment,2:neutral}; microsoft/*
# {0:CONTRADICTION,1:NEUTRAL,2:ENTAILMENT}), so entailment / contradiction indices
# are resolved per-model from config.id2label — never assumed positional.
ENSEMBLE_MODEL_IDS: tuple[str, ...] = (
    "MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli",
    "cross-encoder/nli-deberta-v3-large",
    "microsoft/deberta-large-mnli",
)

_ENTAILMENT_PREFIXES = ("entail",)
_CONTRADICTION_PREFIXES = ("contradict",)


def _resolve_label_index(id2label: dict[int, str], prefixes: tuple[str, ...], role: str) -> int:
    """Find the class index whose id2label string names ``role`` (entailment /
    contradiction). Matches on a lowercased prefix so 'ENTAILMENT'/'entailment'
    both hit. Raises if the model has no such class."""
    for idx, lab in id2label.items():
        norm = str(lab).strip().lower()
        if any(norm.startswith(p) for p in prefixes):
            return idx
    raise RuntimeError(f"id2label {id2label} has no '{role}' class")


class _EnsembleMember:
    """One loaded NLI cross-encoder: tokenizer + eval-mode model + the
    entailment / contradiction indices resolved from its own config.id2label.

    ``predict(premise, hypothesis)`` runs a single deterministic forward pass
    (eval mode, no_grad, no sampling) and returns
    ``(entailment_prob, contradiction_prob)`` via a softmax over the logits,
    computed in fp32 even when the model runs fp16."""

    def __init__(self, model_id: str, device: str, use_fp16: bool) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        from lab.rag._hf_pins import model_revision

        self.model_id = model_id
        self.device = device
        _rev = model_revision(model_id)  # P3.5 pin; None → HEAD until backfilled
        self.tokenizer = AutoTokenizer.from_pretrained(model_id, revision=_rev)
        model = AutoModelForSequenceClassification.from_pretrained(model_id, revision=_rev)
        model.eval()
        if device == "cuda":
            model = model.to(device)
            if use_fp16:
                model = model.half()
        self._model = model
        self._torch = torch
        self.id2label = {int(k): str(v) for k, v in model.config.id2label.items()}
        self.entail_index = _resolve_label_index(self.id2label, _ENTAILMENT_PREFIXES, "entailment")
        self.contra_index = _resolve_label_index(
            self.id2label, _CONTRADICTION_PREFIXES, "contradiction"
        )

    def predict(self, premise: str, hypothesis: str) -> tuple[float, float]:
        torch = self._torch
        inputs = self.tokenizer(
            premise,
            hypothesis,
            return_tensors="pt",
            truncation=True,
            max_length=512,
        )
        if self.device == "cuda":
            inputs = {k: v.to(self.device) for k, v in inputs.items()}
        with torch.no_grad():
            logits = self._model(**inputs).logits[0]
        probs = torch.softmax(logits.float(), dim=-1)
        ent = float(probs[self.entail_index])
        con = float(probs[self.contra_index])
        return max(0.0, min(1.0, ent)), max(0.0, min(1.0, con))


class EnsembleNLIBackend:
    """EXP-075c grounding+refute backend: an ensemble of large DeBERTa NLI
    cross-encoders (:data:`ENSEMBLE_MODEL_IDS`).

    For each member the NLI direction is **premise=span, hypothesis=claim**, and
    the per-class entailment / contradiction indices are read from that member's
    ``config.id2label`` (the orderings differ across the models — never assumed).

    * ``score(claim, span)`` = the ensemble **mean** of the per-model entailment
      probability — how strongly the span entails (grounds) the claim. This is the
      H1 signal that must beat the lexical floor on heavy paraphrase.
    * ``contradiction(claim, span)`` = the ensemble **mean** of the per-model
      contradiction probability — how strongly the span refutes the claim.

    Deterministic: every member runs in eval mode under ``no_grad`` with a single
    forward pass (softmax read, no sampling / no argmax randomness). fp16 weights
    on CUDA for speed/fit; the softmax is always computed in fp32. Members load
    once (lazy singleton via :func:`make_ensemble_backend`) and stay single-
    resident. A small per-(claim, span) cache holds the per-model probability
    vectors so ``score`` and ``contradiction`` share one forward pass."""

    name = "nli_ensemble_deberta_large"

    def __init__(
        self,
        model_ids: tuple[str, ...] | None = None,
        *,
        device: str | None = None,
        use_fp16: bool = True,
        members: list[_EnsembleMember] | None = None,
    ) -> None:
        resolved_device = device if device is not None else _pick_device()
        self.device = resolved_device
        if members is None:
            ids = model_ids if model_ids is not None else ENSEMBLE_MODEL_IDS
            loaded: list[_EnsembleMember] = []
            failures: list[tuple[str, str]] = []
            for mid in ids:
                try:
                    loaded.append(
                        _EnsembleMember(
                            mid, resolved_device, use_fp16 and resolved_device == "cuda"
                        )
                    )
                except Exception as exc:
                    failures.append((mid, repr(exc)[:300]))
            if not loaded:
                raise RuntimeError(f"no ensemble member loaded; failures={failures}")
            members = loaded
            self.load_failures = failures
        else:
            self.load_failures = []
        self.members = members
        # cache of per-model (entailment, contradiction) vectors keyed on (claim, span)
        self._cache: dict[tuple[str, str], tuple[list[float], list[float]]] = {}

    @property
    def model_ids(self) -> list[str]:
        return [m.model_id for m in self.members]

    def _per_model(self, claim: str, span: str) -> tuple[list[float], list[float]]:
        key = (claim, span)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        ents: list[float] = []
        cons: list[float] = []
        for m in self.members:
            ent, con = m.predict(span, claim)  # premise=span, hypothesis=claim
            ents.append(ent)
            cons.append(con)
        self._cache[key] = (ents, cons)
        return ents, cons

    def score(self, claim: str, span: str) -> float:
        ents, _ = self._per_model(claim, span)
        return sum(ents) / len(ents)

    def contradiction(self, claim: str, span: str) -> float:
        _, cons = self._per_model(claim, span)
        return sum(cons) / len(cons)

    def explain(self, claim: str, span: str) -> dict[str, object]:
        """Per-model + aggregate breakdown (for the smoke / diagnostics). Returns
        per-model entailment & contradiction, plus mean & max entailment so the
        mean-vs-max question can be inspected."""
        ents, cons = self._per_model(claim, span)
        return {
            "per_model_entail": dict(zip(self.model_ids, ents, strict=True)),
            "per_model_contra": dict(zip(self.model_ids, cons, strict=True)),
            "mean_entail": sum(ents) / len(ents),
            "max_entail": max(ents),
            "mean_contra": sum(cons) / len(cons),
            "max_contra": max(cons),
        }


# --- lazy singletons + factories ------------------------------------------

_LOCK = threading.RLock()  # reentrant: make_contradiction_backend calls make_grounding_backend
_MINICHECK_BACKEND: MiniCheckBackend | None = None
_CONTRA_BACKEND: MiniCheckPlusNLIBackend | None = None
_ENSEMBLE_BACKEND: EnsembleNLIBackend | None = None


def make_grounding_backend() -> MiniCheckBackend:
    """Return the arm-B grounding backend (lazy singleton; loads MiniCheck once)."""
    global _MINICHECK_BACKEND  # noqa: PLW0603  (module-level lazy singleton)
    with _LOCK:
        if _MINICHECK_BACKEND is None:
            _MINICHECK_BACKEND = MiniCheckBackend()
        return _MINICHECK_BACKEND


def make_contradiction_backend() -> MiniCheckPlusNLIBackend:
    """Return the arm-B' grounding+refute backend (lazy singleton).

    Reuses the arm-B MiniCheck singleton so the grounding model is loaded once and
    shared between arms; loads the small MNLI cross-encoder once."""
    global _CONTRA_BACKEND  # noqa: PLW0603  (module-level lazy singleton)
    with _LOCK:
        if _CONTRA_BACKEND is None:
            _CONTRA_BACKEND = MiniCheckPlusNLIBackend(minicheck_backend=make_grounding_backend())
        return _CONTRA_BACKEND


def make_ensemble_backend() -> EnsembleNLIBackend:
    """Return the EXP-075c large-NLI-ensemble backend (lazy singleton).

    Loads every :data:`ENSEMBLE_MODEL_IDS` member once (skipping any that fail to
    load, recorded on ``.load_failures``) and keeps them single-resident."""
    global _ENSEMBLE_BACKEND  # noqa: PLW0603  (module-level lazy singleton)
    with _LOCK:
        if _ENSEMBLE_BACKEND is None:
            _ENSEMBLE_BACKEND = EnsembleNLIBackend()
        return _ENSEMBLE_BACKEND


# --- smoke ----------------------------------------------------------------

_SMOKE_PAIRS: list[tuple[str, str, str]] = [
    (
        "OBVIOUS SUPPORT",
        "Agents must always be containerized.",
        "Any code that gives a model access to tools MUST declare a container spec; "
        "this is non-negotiable and absolute.",
    ),
    (
        "PARAPHRASE SUPPORT",
        "Every experiment has to persist its results incrementally so a crash can't wipe the run.",
        "ExpRun delivers incremental trace.jsonl flushed per cell and an atomic checkpoint, "
        "so a single kill or OOM does not destroy the cells that ran.",
    ),
    (
        "CONTRADICTION",
        "The lab uses FP8 quantization on its GPU.",
        "The RTX 3080 Ti is Ampere - bf16 yes, FP8 no.",
    ),
    (
        "UNRELATED (abstain)",
        "The charter defines what deployable means.",
        "Pueue socket lives at /run/user/1000 and needs the sandbox-disable flag.",
    ),
]


def _smoke() -> None:
    import torch

    torch.cuda.reset_peak_memory_stats() if torch.cuda.is_available() else None
    base = torch.cuda.memory_allocated() if torch.cuda.is_available() else 0

    ground = make_grounding_backend()
    contra = make_contradiction_backend()

    print(f"\nNLI model: {NLI_MODEL_ID}")
    print(f"NLI id2label: {contra._nli.model.config.id2label}")
    print(f"contradiction_index = {contra.contradiction_index}\n")

    header = f"{'case':22} {'B.score':>9} {'Bp.score':>9} {'Bp.contra':>10}"
    print(header)
    print("-" * len(header))
    for label, claim, span in _SMOKE_PAIRS:
        b = ground.score(claim, span)
        bp = contra.score(claim, span)
        c = contra.contradiction(claim, span)
        print(f"{label:22} {b:9.4f} {bp:9.4f} {c:10.4f}")

    if torch.cuda.is_available():
        resident = torch.cuda.memory_allocated() - base
        peak = torch.cuda.max_memory_allocated()
        print(
            f"\nVRAM: both models resident delta = {resident / 1e6:.0f} MB; "
            f"peak allocated = {peak / 1e6:.0f} MB "
            f"(torch.cuda.memory_allocated / max_memory_allocated)"
        )
    else:
        print("\nVRAM: CUDA not available in this process — footprint unmeasured.")


_ENSEMBLE_SMOKE_PAIRS: list[tuple[str, str, str]] = [
    (
        "OBVIOUS SUPPORT",
        "Agents must always be containerized.",
        "Any code that gives a model access to tools MUST declare a container spec; "
        "this is non-negotiable and absolute.",
    ),
    (
        "HEAVY PARAPHRASE",
        "Owning the hardware your models run on frees you from being tied to one provider.",
        "Cost, control, privacy, ownership, no vendor lock-in, and the freedom to run "
        "agents wherever and as often as we want.",
    ),
    (
        "PROSE CONTRADICTION",
        "The lab's GPU supports FP8 arithmetic.",
        "The RTX 3080 Ti is Ampere - it supports bf16 but not FP8.",
    ),
    (
        "UNRELATED (abstain)",
        "The charter defines what deployable means.",
        "The pueue socket lives at /run/user/1000 and needs the sandbox-disable flag.",
    ),
]


def _smoke_ensemble() -> None:
    import torch

    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    base = torch.cuda.memory_allocated() if torch.cuda.is_available() else 0

    ens = make_ensemble_backend()

    print(f"\nensemble backend: {ens.name}")
    print(f"device: {ens.device}")
    print(f"members ({len(ens.members)}):")
    for m in ens.members:
        print(
            f"  - {m.model_id}\n"
            f"      id2label={m.id2label}  entail_index={m.entail_index}  "
            f"contra_index={m.contra_index}"
        )
    if ens.load_failures:
        print("LOAD FAILURES:")
        for mid, err in ens.load_failures:
            print(f"  - {mid}: {err}")
    else:
        print("all members loaded cleanly")

    if torch.cuda.is_available():
        resident = torch.cuda.memory_allocated() - base
        print(
            f"\nVRAM (ensemble resident): +{resident / 1e6:.0f} MB "
            f"(torch.cuda.memory_allocated delta)"
        )

    for label, claim, span in _ENSEMBLE_SMOKE_PAIRS:
        info = ens.explain(claim, span)
        print(f"\n=== {label} ===")
        print(f"  claim: {claim}")
        print(f"  span : {span}")
        per_e = info["per_model_entail"]
        per_c = info["per_model_contra"]
        assert isinstance(per_e, dict)
        assert isinstance(per_c, dict)
        for mid in ens.model_ids:
            short = mid.split("/")[-1]
            print(f"    {short:45} entail={per_e[mid]:.4f}  contra={per_c[mid]:.4f}")
        print(
            f"    {'ENSEMBLE':45} "
            f"score(mean_entail)={info['mean_entail']:.4f}  "
            f"contradiction(mean_contra)={info['mean_contra']:.4f}"
        )
        print(
            f"    {'(aggregation check)':45} "
            f"max_entail={info['max_entail']:.4f}  max_contra={info['max_contra']:.4f}"
        )

    if torch.cuda.is_available():
        peak = torch.cuda.max_memory_allocated()
        print(
            f"\nVRAM peak allocated during smoke = {peak / 1e6:.0f} MB "
            f"(torch.cuda.max_memory_allocated)"
        )
    else:
        print("\nVRAM: CUDA not available in this process — footprint unmeasured.")


if __name__ == "__main__":
    import sys

    if "ensemble" in sys.argv[1:]:
        _smoke_ensemble()
    else:
        _smoke()
