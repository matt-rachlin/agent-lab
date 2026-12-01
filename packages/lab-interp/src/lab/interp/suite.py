"""interp-suite — activation-level "why did my agent do that" over a deployed
LOCAL-model agent (Wave-4 assurance, roadmap §58).

REUSE, not a parallel stack. This module composes the EXISTING lab.interp
toolkit and adds nothing to the capture/probe primitives:

* activation capture is :func:`lab.interp.hooks.install_activation_cache`
  (a real TransformerLens ``run_with_cache`` — see :mod:`lab.interp.hooks`);
* the read-out is :func:`lab.interp.probes.attach_linear_probe` /
  :class:`lab.interp.probes.LinearProbe` (``.fit`` / ``.logits`` / ``.evaluate``).

On top of those it adds exactly two things:

1. a deployed-agent **tie-in** (:func:`decision_prompt_from_interaction`,
   :func:`explain_interaction`) that turns ONE deployed interaction's decision —
   a heddle ``InteractionRecord`` from :mod:`lab.heddle.runs.interaction` — into
   a probe input; and
2. a :class:`WhyReport` that packages the probe read-out as an interpretable
   "why this decision" signal (predicted concept + calibrated confidence + the
   probe's own held-out accuracy, so the caller can weight the evidence).

HONEST BOUNDARY — LOCAL models only. Activation-level interpretability needs a
LOCAL model whose weights are loaded under TransformerLens. A deployed agent
backed by a CLOUD model exposes NO activations to introspect, so this capability
applies only to LOCAL-model interactions. :func:`explain_interaction` REFUSES
(raises :class:`CloudModelBoundary`) on a cloud-backed interaction rather than
fabricating a signal — the boundary is named, not faked.

CORRELATIONAL, not causal. A probe read-out is observational evidence (the
:mod:`lab.interp.probes` docstring; ADR-054 §2): it says a concept is *linearly
decodable* from the decision's activations, not that it *caused* the decision.
Pair it with an intervention (:meth:`lab.interp.hooks.ActivationCacheHandle.run_with_intervention`)
for a causal claim; :meth:`WhyReport.explanation` states this inline.

DAG (ADR-017). lab-interp depends only on lab-core. This module does NOT import
lab.heddle — the deployed-agent tie-in reads an interaction *structurally* via
:class:`InteractionLike` (a ``Protocol`` that a heddle ``InteractionRecord``
satisfies), so the tie-in is real without an upward interp→heddle import edge.

Lazy torch, like the rest of lab.interp: ``import lab.interp.suite`` is clean on
a box without the optional ``interp`` extra; torch is imported inside methods.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from lab.interp.probes import LinearProbe, attach_linear_probe

if TYPE_CHECKING:  # pragma: no cover - typing-only imports
    from lab.interp.hooks import ActivationCacheHandle


class CloudModelBoundary(RuntimeError):
    """Raised when activation-level interp is asked for a CLOUD-model decision.

    A cloud-backed interaction has no local weights loaded, so there are no
    activations to capture — the honest boundary of this capability. Callers
    that want to introspect must serve the agent on a local model.
    """


# --------------------------------------------------------------------------- #
# Structural view of a deployed interaction (no import of lab.heddle)
# --------------------------------------------------------------------------- #


@runtime_checkable
class DecisionLike(Protocol):
    """The fields :class:`lab.heddle.runs.interaction.Decision` exposes.

    Read-only ``@property`` members so a FROZEN dataclass (``Decision``, whose
    fields mypy treats as read-only) satisfies the Protocol — a mutable Protocol
    attribute would reject a frozen implementer.
    """

    @property
    def seq(self) -> int: ...

    @property
    def kind(self) -> str: ...

    @property
    def detail(self) -> str: ...


@runtime_checkable
class LLMCallLike(Protocol):
    """The one field of an interaction LM call the tie-in reads: its model id.

    Read-only ``@property`` for the same frozen-dataclass reason as
    :class:`DecisionLike` (``LLMCall`` is frozen).
    """

    @property
    def model(self) -> str: ...


@runtime_checkable
class InteractionLike(Protocol):
    """Structural view of a heddle ``InteractionRecord`` (the deployed trace).

    A ``lab.heddle.runs.interaction.InteractionRecord`` satisfies this Protocol
    exactly, so :func:`explain_interaction` accepts one without lab.interp
    importing lab.heddle (keeping the ADR-017 DAG: interp depends only on
    lab-core).

    ``decisions`` / ``llm_calls`` are read-only ``@property`` members so the
    Protocol is COVARIANT in their element types — a concrete
    ``list[Decision]`` / ``list[LLMCall]`` satisfies ``Sequence[DecisionLike]``
    / ``Sequence[LLMCallLike]`` (a plain mutable Protocol attribute would be
    invariant and reject the concrete list).
    """

    interaction_id: str
    request: str
    response: str

    @property
    def decisions(self) -> Sequence[DecisionLike]: ...

    @property
    def llm_calls(self) -> Sequence[LLMCallLike]: ...


#: Substrings that mark a model id as a hosted/cloud model with no local weights.
#: Matched case-insensitively against an interaction's LM ``model`` ids. This is a
#: deliberately conservative denylist: an id that matches is cloud (refuse), and
#: :func:`explain_interaction` additionally requires the interaction's model to
#: match the probe's LOCAL model, so an unknown id can never be silently treated
#: as introspectable.
CLOUD_MODEL_MARKERS: tuple[str, ...] = (
    "gpt-3.5",
    "gpt-4",
    "gpt-5",
    "o1",
    "o3",
    "o4",
    "claude",
    "sonnet",
    "opus",
    "haiku",
    "gemini",
    "openai/",
    "anthropic/",
    "google/",
    "command-r",
    "mistral-large",
    "grok",
)


def is_cloud_model(model_name: str) -> bool:
    """True if ``model_name`` names a hosted/cloud model (no local activations).

    Substring match against :data:`CLOUD_MODEL_MARKERS`, case-insensitive. Used
    by :func:`explain_interaction` to refuse an interaction it cannot honestly
    introspect.
    """
    lowered = model_name.lower()
    return any(marker in lowered for marker in CLOUD_MODEL_MARKERS)


# --------------------------------------------------------------------------- #
# The "why" report
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class WhyReport:
    """An interpretable "why did the agent decide that" signal for ONE decision.

    Produced by :meth:`DecisionProbe.explain` (or :func:`explain_interaction`).
    ``scores`` maps each concept name to the probe's softmax probability at the
    decision's activations; ``predicted_concept`` is the argmax and
    ``confidence`` its probability. ``probe_accuracy`` is the probe's own
    held-out accuracy — the weight the caller should put on the read-out.
    ``causal`` is always ``False``: a probe is correlational (ADR-054 §2).
    """

    model_name: str
    hook_point: str
    decision_prompt: str
    concepts: tuple[str, ...]
    predicted_concept: str
    scores: dict[str, float]
    confidence: float
    probe_accuracy: float
    interaction_id: str | None = None
    causal: bool = False

    def explanation(self) -> str:
        """A one-line, human-readable rendering of the "why" signal."""
        where = f"interaction {self.interaction_id}" if self.interaction_id else "the decision"
        return (
            f"At {self.hook_point} of {self.model_name}, {where}'s activations read "
            f"as '{self.predicted_concept}' (p={self.confidence:.2f}; probe "
            f"held-out acc={self.probe_accuracy:.2f}). Correlational evidence — a "
            f"linear read-out, not a causal claim; pair with an activation "
            f"intervention to confirm."
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "hook_point": self.hook_point,
            "decision_prompt": self.decision_prompt,
            "concepts": list(self.concepts),
            "predicted_concept": self.predicted_concept,
            "scores": dict(self.scores),
            "confidence": self.confidence,
            "probe_accuracy": self.probe_accuracy,
            "interaction_id": self.interaction_id,
            "causal": self.causal,
            "explanation": self.explanation(),
        }


# --------------------------------------------------------------------------- #
# The suite: a trained decision probe that reads a "why" off new decisions
# --------------------------------------------------------------------------- #


@dataclass
class DecisionProbe:
    """A trained :class:`lab.interp.probes.LinearProbe` that reads a named concept
    off a deployed model's activations for a decision.

    Construct via :func:`train_decision_probe`. ``concepts`` names the probe's
    output classes (index i ↔ ``concepts[i]``); ``accuracy`` is the probe's
    held-out accuracy (or train accuracy when no eval set was given).
    """

    probe: LinearProbe
    concepts: tuple[str, ...]
    model_name: str
    hook_point: str
    accuracy: float

    def explain(self, decision_prompt: str, *, interaction_id: str | None = None) -> WhyReport:
        """Capture activations for ``decision_prompt`` and read the probe.

        The read-out is a REAL forward pass: :meth:`LinearProbe.logits` calls the
        bound cache handle's ``forward`` on ``decision_prompt`` and applies the
        trained head. Returns a :class:`WhyReport` with the softmax over concepts.
        """
        logits = self.probe.logits([decision_prompt])
        probs = _softmax_row(logits)
        scores = {concept: float(probs[i]) for i, concept in enumerate(self.concepts)}
        top_idx = max(range(len(self.concepts)), key=lambda i: probs[i])
        return WhyReport(
            model_name=self.model_name,
            hook_point=self.hook_point,
            decision_prompt=decision_prompt,
            concepts=self.concepts,
            predicted_concept=self.concepts[top_idx],
            scores=scores,
            confidence=float(probs[top_idx]),
            probe_accuracy=self.accuracy,
            interaction_id=interaction_id,
        )


def _softmax_row(logits: Any) -> list[float]:
    """Softmax the first (and only) row of a ``[1, n]`` logits tensor → list."""
    import torch  # pyright: ignore[reportMissingImports]  # optional GPU dep, absent in lean/CI venv

    with torch.no_grad():
        row = torch.as_tensor(logits).reshape(-1)  # pyright: ignore[reportPrivateImportUsage]
        return [float(x) for x in torch.softmax(row, dim=-1).tolist()]  # pyright: ignore[reportPrivateImportUsage]


def train_decision_probe(
    handle: ActivationCacheHandle,
    hook_point: str,
    concepts: Sequence[str],
    prompts: Sequence[str],
    labels: Sequence[int],
    *,
    model_name: str,
    position: int = -1,
    epochs: int = 200,
    lr: float = 1e-2,
    eval_prompts: Sequence[str] | None = None,
    eval_labels: Sequence[int] | None = None,
) -> DecisionProbe:
    """Fit a :class:`DecisionProbe` at ``hook_point`` to distinguish ``concepts``.

    Thin composition over the existing toolkit: :func:`attach_linear_probe`
    (bind) → :meth:`LinearProbe.fit` (train) → :meth:`LinearProbe.evaluate`
    (score). ``concepts[i]`` is the human name of class ``i`` in ``labels``.

    When ``eval_prompts``/``eval_labels`` are given the reported ``accuracy`` is
    HELD-OUT (the honest number); otherwise it is the train-set accuracy (a
    smoke signal — the probe scoring the data it was fit on).
    """
    if len(prompts) != len(labels):
        raise ValueError("prompts and labels must be the same length")
    output_dim = len(concepts)
    probe = attach_linear_probe(handle, hook_point, output_dim, position=position)
    probe.fit(list(prompts), list(labels), epochs=epochs, lr=lr)
    if eval_prompts is not None and eval_labels is not None:
        result = probe.evaluate(list(eval_prompts), list(eval_labels))
    else:
        result = probe.evaluate(list(prompts), list(labels))
    return DecisionProbe(
        probe=probe,
        concepts=tuple(concepts),
        model_name=model_name,
        hook_point=hook_point,
        accuracy=float(result["accuracy"]),
    )


# --------------------------------------------------------------------------- #
# Deployed-agent tie-in — map a heddle interaction's decision to a probe input
# --------------------------------------------------------------------------- #

#: Default template turning an interaction's request + chosen decision into the
#: activation-capture prompt. Kept simple + first-person so the model's
#: representation is over the deployed context, not a meta-description of it.
DEFAULT_DECISION_TEMPLATE = "User request: {request}\nAgent decision: {decision}"


def decision_prompt_from_interaction(
    record: InteractionLike,
    *,
    decision_index: int = -1,
    template: str = DEFAULT_DECISION_TEMPLATE,
) -> str:
    """Build the probe's activation-capture prompt from ONE interaction's decision.

    Uses ``record.request`` and the decision at ``decision_index`` (default: the
    last decision). When the interaction recorded no explicit decision, falls
    back to the agent's ``response`` as the "decision" text — so a bare
    request→response interaction is still explainable.
    """
    decisions = list(record.decisions)
    decision = decisions[decision_index].detail if decisions else record.response
    return template.format(request=record.request, decision=decision)


def explain_interaction(
    probe: DecisionProbe,
    record: InteractionLike,
    *,
    decision_index: int = -1,
    template: str = DEFAULT_DECISION_TEMPLATE,
    allow_cloud: bool = False,
) -> WhyReport:
    """Explain ONE deployed interaction's decision with a trained probe.

    Enforces the LOCAL-model boundary before capturing anything:

    * an interaction with NO LM calls, or one whose model is cloud-hosted
      (:func:`is_cloud_model`), raises :class:`CloudModelBoundary` — there are no
      local activations to introspect;
    * an interaction whose model does NOT match the probe's ``model_name`` also
      raises :class:`CloudModelBoundary`: the probe reads THAT local model's
      activations and cannot speak to a decision another model made.

    ``allow_cloud=True`` bypasses the cloud check only (never the model-match
    check) — for tests that stub the capture handle.
    """
    models = [c.model for c in record.llm_calls]
    if not models:
        raise CloudModelBoundary(
            f"interaction {record.interaction_id!r} has no LM calls — nothing local "
            f"to introspect (activation-level interp needs a loaded local model)"
        )
    if not allow_cloud:
        cloud = sorted({m for m in models if is_cloud_model(m)})
        if cloud:
            raise CloudModelBoundary(
                f"interaction {record.interaction_id!r} ran cloud model(s) {cloud}: a "
                f"cloud-backed agent has no local activations to capture. "
                f"Activation-level interp applies to LOCAL-model deployed agents only."
            )
    if not any(m == probe.model_name for m in models):
        raise CloudModelBoundary(
            f"interaction {record.interaction_id!r} ran {sorted(set(models))}, but the "
            f"probe reads {probe.model_name!r}'s activations — the probe can only "
            f"explain a decision made by the model whose activations it captures."
        )
    prompt = decision_prompt_from_interaction(
        record, decision_index=decision_index, template=template
    )
    return probe.explain(prompt, interaction_id=record.interaction_id)


__all__ = [
    "CLOUD_MODEL_MARKERS",
    "DEFAULT_DECISION_TEMPLATE",
    "CloudModelBoundary",
    "DecisionLike",
    "DecisionProbe",
    "InteractionLike",
    "LLMCallLike",
    "WhyReport",
    "decision_prompt_from_interaction",
    "explain_interaction",
    "is_cloud_model",
    "train_decision_probe",
]
