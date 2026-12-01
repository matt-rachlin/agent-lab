"""media_generator body — an LLM driving diffusion generation as tools (Phase 4).

# CONTAINER_SPEC: conf/agents/diffusion-tools.yaml
# HARNESS_TIER: H3 (single body: plan -> call generation tools -> emit)

The point of the whole diffusion domain (plan §4 Phase 4): a model that composes
generation as a tool loop — generate → critique → edit/upscale/cutout → refine.
This is a thin caller of the Lab Agent Runtime (:func:`run_agent`): it builds the
seven typed tools (:func:`lab.bodies.media_generator.tools.build_tools`) and drives
the model over them. **The moment tools exist, ADR-039 binds** — the body declares
its container spec above and runs under it; every GPU op executes out-of-process on
the host (the body process loads no model, plan §2.2).

Verification posture is ``NONE`` (``lab.bodies._verification_registry``): the body
emits *pixels* (content-addressed artifacts), not graded factual claims. Its
outputs are measured by the ``lab.eval.scorers.diffusion`` suite + the C2PA
provenance stamp on every persisted asset, not by a claim verifier.

Follows the 2026-06-19 ``prior_memory`` kwarg convention so
:class:`lab.bodies.episodic.EpisodicBody` can wrap it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from lab.bodies._episodic_types import PriorMemory, format_prior_memory_preamble
from lab.bodies.media_generator.tools import (
    MEDIA_GENERATOR_ACTOR,
    MediaBackend,
    build_tools,
)
from lab.core.settings import get_settings
from lab.platform.agent_runtime import run_agent

__all__ = ["MediaGenerationResult", "media_generator"]

#: The model is allowed to write persisted artifacts (write_local) and read
#: (critique/score). ``irreversible`` stays denied.
_ALLOWED_SIDE_EFFECTS = frozenset({"read", "external_read", "write_local"})

#: Default driver — a tool-calling local model (override per call).
_DEFAULT_MODEL = "qwen3-4b-ft-toolcall-q4-latest"

_SYSTEM = (
    "You are a visual-generation agent. You fulfil an image brief by calling the "
    "generation tools available to you: generate_image to render, critique_image to "
    "check an image against the brief, score_image for an objective metric, edit_image "
    "to inpaint/fix a region, upscale and cutout for finishing, and refine to run an "
    "automatic generate-critique-regenerate loop. Work iteratively: generate, then "
    "critique or score, then improve, until the image clearly satisfies every element "
    "of the brief. Always report the final artifact's sha256."
)


@dataclass(frozen=True, slots=True)
class MediaGenerationResult:
    """Outcome of a media_generator run."""

    task: str
    tool_calls: int
    stop_reason: str
    final_message: str
    #: Artifact sha256s observed across the run's tool results (best-effort).
    artifact_shas: tuple[str, ...]


def _collect_shas(tool_results: list[dict[str, Any]]) -> tuple[str, ...]:
    """Gather artifact sha256s from the run's tool results (order-preserving)."""
    shas: list[str] = []
    seen: set[str] = set()
    for r in tool_results:
        payload = r.get("result")
        if not isinstance(payload, dict):
            continue
        candidates: list[Any] = list(payload.get("artifact_shas") or [])
        for key in ("sha256", "best_sha"):
            val = payload.get(key)
            if isinstance(val, str) and val:
                candidates.append(val)
        for c in candidates:
            if isinstance(c, str) and c and c not in seen:
                seen.add(c)
                shas.append(c)
    return tuple(shas)


def media_generator(
    *,
    task: str,
    backend: MediaBackend | None = None,
    model: str = _DEFAULT_MODEL,
    max_tool_calls: int = 16,
    timeout: int = 180,
    num_ctx: int | None = None,
    litellm_key: str | None = None,
    prior_memory: PriorMemory = None,
) -> MediaGenerationResult:
    """Drive the media_generator agent over a visual brief and return the outcome.

    Args:
        task: the image brief (e.g. "a photo of a red cube on a blue sphere, then
            improve it until the critic scores >= 0.8").
        backend: injected :class:`MediaBackend` (default: env-selected — the
            ``.venv-diffusion`` subprocess backend on the host, or the UDS client
            in the container per ``LAB_MEDIA_BACKEND``).
        model: the tool-calling driver model.
        prior_memory: optional recalled episodic entries (2026-06-19 convention);
            when non-empty a compact preamble is prepended to the task prompt.

    Returns:
        A :class:`MediaGenerationResult` with the tool-call count, stop reason, the
        model's final message, and every artifact sha256 the run produced.

    Notes:
        ADR-039: this body runs under ``conf/agents/diffusion-tools.yaml``; the
        container gets the tool surface, not the GPU (plan §2.2). ``run_agent``
        refuses a tool surface outside the approved container unless the marker is
        set (the dispatch path sets it; tests set it via the root conftest).
    """
    settings = get_settings()
    key = litellm_key if litellm_key is not None else settings.litellm_key

    preamble = format_prior_memory_preamble(prior_memory)
    user = f"{preamble}Image brief: {task}" if preamble else f"Image brief: {task}"

    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_SYSTEM,
        user=user,
        tools=build_tools(backend),
        actor=MEDIA_GENERATOR_ACTOR,
        allow_side_effects=_ALLOWED_SIDE_EFFECTS,
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
        num_ctx=num_ctx,
        force_final_message=True,
    )
    final = ""
    for msg in reversed(res.messages):
        if msg.get("role") == "assistant" and isinstance(msg.get("content"), str):
            final = msg["content"]
            break
    return MediaGenerationResult(
        task=task,
        tool_calls=res.tool_calls,
        stop_reason=res.stop_reason,
        final_message=final,
        artifact_shas=_collect_shas(res.tool_results),
    )
