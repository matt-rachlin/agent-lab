"""GUI-Owl-7B-backed screenshot-grounded GUI action body.

Wires GUI-Owl-7B (arXiv 2508.15144, HF ``mPLUG/GUI-Owl-7B`` rev
``7c1644c0288da07435a485701d0fea0ac353f38a``) at bf16 on the lab's
single RTX 3080 Ti (12 GB). The model is loaded lazily on the first
:func:`gui_act` call so that import-time + Action-type consumers don't
pay the 16 GB safetensors load.

The published abstract numbers for GUI-Owl-7B (foundation-model only)
are AndroidWorld 66.4 / OSWorld 29.4 (per the abstract of 2508.15144);
the Mobile-Agent-v3 framework wrapper takes those to 73.3 / 37.7. This
body wires the FOUNDATION-MODEL path; the framework wrapper is an
EXP-050b follow-on.

Local path expected at :data:`MODEL_LOCAL_DIR`. Override via the
``LAB_GUI_OWL_MODEL_DIR`` env var if the lab's canonical model mirror
moves.

Output protocol: the prompt asks the model to emit a single JSON object
matching the :class:`Action` dataclass shape; the body parses it and
raises :class:`ValueError` if the response is unparseable (which the
caller turns into a null-Action cell on the EXP-050 smoke gate).
"""

from __future__ import annotations

import atexit
import contextlib
import json
import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from lab.bodies.gui_act.prompts import SYSTEM_PROMPT
from lab.platform.composition_evidence import (
    ActorIdentity,
    Envelope,
    EvidenceFamily,
    EvidenceItem,
    PostActionState,
    VerdictEvidence,
)

if TYPE_CHECKING:
    from PIL.Image import Image

logger = logging.getLogger(__name__)

#: COMP-11 machine-readable disposition. ``gui_act`` returns a *proposed* action
#: BEFORE it executes; correctness cannot be checked at this boundary without the
#: observed post-action environment state (or a gold trajectory), which lives in
#: an outer control loop (Heddle/Bodies), not this function.
COMP11_DISPOSITION = "unverifiable_at_proposal_boundary"

# Grounding actions target a screen region (target_bbox); control actions do not.
# The control set (Codex EXPANSIONS gui_act.py:42) adds task completion, waiting,
# app launch, and structured back-navigation/recovery — the vocabulary AndroidWorld
# / OSWorld trajectories need beyond raw click/type/swipe/key.
GROUNDING_ACTIONS: tuple[str, ...] = ("click", "type", "swipe", "key")
CONTROL_ACTIONS: tuple[str, ...] = ("complete", "wait", "open_app", "navigate_back")
VALID_ACTIONS: tuple[str, ...] = GROUNDING_ACTIONS + CONTROL_ACTIONS

ActionType = Literal[
    "click", "type", "swipe", "key", "complete", "wait", "open_app", "navigate_back"
]

# Canonical local path for the vendored GUI-Owl-7B bf16 weights. Override
# via env var when the model mirror moves.
MODEL_LOCAL_DIR_DEFAULT = "/data/lab/models/gui-owl-7b-bf16"


@dataclass(frozen=True)
class Action:
    """A single grounded GUI action emitted by :func:`gui_act`."""

    type: ActionType
    target_bbox: tuple[int, int, int, int] | None
    args: dict[str, object]


# --------------------------------------------------------------------------
# Lazy model + processor loading.
# --------------------------------------------------------------------------

_model_lock = threading.Lock()
_model: Any = None  # transformers Qwen2_5_VLForConditionalGeneration
_processor: Any = None  # transformers AutoProcessor

# The GUI-Owl-7B model is ~14 GB bf16 on a 12 GB card; once loaded it must hold
# the GPU lease for the lifetime of the process so another sweep can't load a
# second big model and OOM the box.
_gpu_lease_stack: contextlib.ExitStack | None = None


def _ensure_gpu_lease() -> None:
    """Acquire a process-wide GPU lease for the GUI-Owl model load."""
    global _gpu_lease_stack  # noqa: PLW0603
    if _gpu_lease_stack is not None:
        return
    from lab.platform.gpu_coordination import with_gpu_for

    _gpu_lease_stack = contextlib.ExitStack()
    _gpu_lease_stack.enter_context(with_gpu_for("gui-owl-7b-bf16", vram_threshold_mb=12000))
    atexit.register(_gpu_lease_stack.close)


def _resolve_model_dir() -> Path:
    return Path(os.environ.get("LAB_GUI_OWL_MODEL_DIR", MODEL_LOCAL_DIR_DEFAULT))


def _load_model() -> tuple[Any, Any]:
    """Lazily load the bf16 model + processor; idempotent under threads."""
    global _model, _processor
    if _model is not None and _processor is not None:
        return _model, _processor
    with _model_lock:
        if _model is not None and _processor is not None:
            return _model, _processor
        _ensure_gpu_lease()
        import torch  # pyright: ignore[reportMissingImports]  # optional GPU dep, absent in lean/CI venv
        from transformers import (  # pyright: ignore[reportMissingImports]  # optional dep, absent in lean/CI venv
            AutoProcessor,
            Qwen2_5_VLForConditionalGeneration,
        )

        model_dir = _resolve_model_dir()
        if not model_dir.exists():
            raise RuntimeError(
                f"GUI-Owl-7B weights not found at {model_dir}; "
                "vendor via `huggingface-cli download mPLUG/GUI-Owl-7B "
                f"--local-dir {model_dir}` or override LAB_GUI_OWL_MODEL_DIR."
            )
        logger.info("Loading GUI-Owl-7B from %s (bf16)", model_dir)
        bf16 = torch.bfloat16  # pyright: ignore[reportPrivateImportUsage]
        model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
            model_dir,
            dtype=bf16,
            device_map="cuda",
            revision="main",
        )
        processor = AutoProcessor.from_pretrained(  # type: ignore[no-untyped-call]  # transformers stub variance across venv extras (2026-07-14)
            model_dir, revision="main"
        )
        model.eval()
        _model, _processor = model, processor
        return _model, _processor


# --------------------------------------------------------------------------
# Response parsing.
# --------------------------------------------------------------------------


def _balanced_json_objects(text: str) -> list[str]:
    """Find brace-balanced ``{...}`` spans in ``text``.

    Tracks nesting depth so nested objects don't break the outer span
    (e.g. ``{"a": {"b": 1}}`` returns the full outer span, not ``{"b": 1}``
    alone). Quoted strings are honored — braces inside ``"..."`` don't
    count.
    """
    spans: list[str] = []
    depth = 0
    start = -1
    in_string = False
    escape = False
    for i, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                spans.append(text[start : i + 1])
                start = -1
    return spans


def _parse_action(text: str) -> Action:
    """Parse a GUI-Owl response into an :class:`Action`.

    The prompt asks for a bare JSON object; in practice models add minor
    chrome (whitespace, occasional markdown fence). This parser finds the
    first brace-balanced JSON object containing a ``"type"`` key and
    validates its shape.
    """
    candidates = _balanced_json_objects(text)
    if not candidates:
        raise ValueError(f"no JSON object in response: {text[:200]!r}")
    parsed: dict[str, object] | None = None
    last_err: Exception | None = None
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError as exc:
            last_err = exc
            continue
        if isinstance(obj, dict) and "type" in obj:
            parsed = obj
            break
    if parsed is None:
        raise ValueError(
            f"could not parse Action JSON from response (last err: {last_err}): {text[:200]!r}"
        )
    raw_type = parsed.get("type")
    if raw_type not in VALID_ACTIONS:
        raise ValueError(f"unknown action type {raw_type!r}")
    bbox_raw = parsed.get("target_bbox")
    bbox: tuple[int, int, int, int] | None
    if bbox_raw is None:
        bbox = None
    elif (
        isinstance(bbox_raw, list)
        and len(bbox_raw) == 4
        and all(isinstance(v, int | float) for v in bbox_raw)
    ):
        bbox = (int(bbox_raw[0]), int(bbox_raw[1]), int(bbox_raw[2]), int(bbox_raw[3]))
    else:
        raise ValueError(f"target_bbox must be 4-int list or null, got {bbox_raw!r}")
    # Control actions are not screen-grounded — a stray bbox on them signals a
    # malformed emission (e.g. the model hallucinated a target for `complete`).
    if raw_type in CONTROL_ACTIONS and bbox is not None:
        raise ValueError(f"control action {raw_type!r} must not carry a target_bbox")
    args_raw = parsed.get("args") or {}
    if not isinstance(args_raw, dict):
        raise ValueError(f"args must be a dict, got {type(args_raw).__name__}")
    # raw_type is validated against VALID_ACTIONS above; narrow for the type checker.
    return Action(type=cast("ActionType", raw_type), target_bbox=bbox, args=dict(args_raw))


def is_terminal(action: Action) -> bool:
    """True when the action signals the model considers the task finished."""
    return action.type == "complete"


# --------------------------------------------------------------------------
# COMP-11 — explicit post-state verification boundary.
# --------------------------------------------------------------------------


def _action_payload(action: Action) -> dict[str, object]:
    return {"type": action.type, "target_bbox": action.target_bbox, "args": dict(action.args)}


def proposal_envelope(action: Action, *, instruction: str, actor: str = "gui_act") -> Envelope:
    """Wrap a *proposed* :class:`Action` in an actor-bound evidence envelope (COMP-11).

    The proposal boundary is honest about what it does NOT know: the
    ``POST_ACTION_STATE`` family is ``UNAVAILABLE`` (the action has not executed,
    so no post-state has been observed) and the ``VERDICT`` is ``UNAVAILABLE``
    (:data:`COMP11_DISPOSITION`). Therefore a proposal-only envelope is never
    ``verified`` — schema-valid coordinates are not a successful real-world action.
    """
    env = Envelope.of(_action_payload(action), actor=actor).add(
        EvidenceItem.identity(ActorIdentity(actor=actor, role="gui_proposer")),
    )
    env = env.add(
        EvidenceItem.unavailable(
            EvidenceFamily.POST_ACTION_STATE,
            reason=f"action proposed for {instruction!r} but not executed; post-state not observed",
            actor=actor,
        ),
        EvidenceItem.unavailable(
            EvidenceFamily.VERDICT,
            reason=COMP11_DISPOSITION,
            actor=actor,
        ),
    )
    return env


def attach_observed_post_state(
    envelope: Envelope,
    *,
    action_id: str,
    digest: str,
    detail: str = "",
    actor: str = "gui_executor",
    verdict: VerdictEvidence | None = None,
) -> Envelope:
    """Outer-adapter operation: attach an OBSERVED post-action state (COMP-11).

    This is deliberately a **separate, explicit** call an outer executor
    (Heddle/Bodies control loop) makes AFTER it dispatches the action and
    observes the resulting environment state — it is not something the
    proposal boundary can do for itself. Attaching an observed state moves the
    ``POST_ACTION_STATE`` family to ``PRESENT``; supplying a real ``verdict``
    (e.g. a gold-trajectory match) is what can finally make the envelope
    ``verified``. Without that verdict the run is still not verified.
    """
    env = envelope.add(
        EvidenceItem.post_state(
            PostActionState(action_id=action_id, observed=True, digest=digest, detail=detail),
            actor=actor,
        )
    )
    if verdict is not None:
        env = env.add(EvidenceItem.verdict_present(verdict))
    return env


# --------------------------------------------------------------------------
# Public body.
# --------------------------------------------------------------------------


def gui_act(
    *,
    screenshot_path: Path,
    instruction: str,
    model: str = "gui-owl-7b-bf16",
    seed: int = 0,
) -> Action:
    """GUI-Owl-7B screenshot-grounded GUI action body.

    Loads the model lazily, runs vision-grounded inference on the
    (screenshot, instruction) pair, parses the JSON response into an
    :class:`Action`, and returns it. Pre-reg:
    ``docs/exp/EXP-050-gui-owl-deploy-smoke.md``.

    Args:
        screenshot_path: Path to a PNG/JPEG capture of the current screen.
        instruction: Natural-language task instruction to ground.
        model: Hosting handle. Default ``gui-owl-7b-bf16`` (the only
            supported value at this commit; the field is forward-looking
            for the EXP-050b framework wrapper).
        seed: Sampling seed. ADR-004 expects N>=8 distinct seeds at sweep
            time; the body honors the seed via torch generator.

    Returns:
        :class:`Action` — the next grounded action to dispatch.

    Raises:
        ValueError: If the model output cannot be parsed into Action.
        RuntimeError: If the model weights aren't vendored locally.
        FileNotFoundError: If screenshot_path doesn't exist.
    """
    if model != "gui-owl-7b-bf16":
        raise ValueError(f"only model='gui-owl-7b-bf16' is wired at this commit; got {model!r}")
    screenshot_path = Path(screenshot_path)
    if not screenshot_path.exists():
        raise FileNotFoundError(f"screenshot not found: {screenshot_path}")
    from PIL import Image as _PILImage  # local import — image deps are large

    image: Image = _PILImage.open(screenshot_path).convert("RGB")

    mdl, processor = _load_model()
    import torch  # pyright: ignore[reportMissingImports]  # optional GPU dep, absent in lean/CI venv

    messages = [
        {
            "role": "system",
            "content": [{"type": "text", "text": SYSTEM_PROMPT}],
        },
        {
            "role": "user",
            "content": [
                {"type": "image", "image": image},
                {"type": "text", "text": instruction},
            ],
        },
    ]
    text_prompt = processor.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    inputs = processor(
        text=[text_prompt],
        images=[image],
        return_tensors="pt",
        padding=True,
    ).to("cuda")

    generator = torch.Generator(device="cuda").manual_seed(seed)  # pyright: ignore[reportPrivateImportUsage]
    with torch.inference_mode():
        gen_ids = mdl.generate(
            **inputs,
            max_new_tokens=512,
            do_sample=False,  # greedy: gui_act is single-action, not k-best
            temperature=1.0,
            generator=generator,
        )
    new_token_ids = gen_ids[:, inputs.input_ids.shape[1] :]
    text = processor.batch_decode(
        new_token_ids,
        skip_special_tokens=True,
        clean_up_tokenization_spaces=False,
    )[0]
    return _parse_action(text)


__all__ = [
    "COMP11_DISPOSITION",
    "CONTROL_ACTIONS",
    "GROUNDING_ACTIONS",
    "VALID_ACTIONS",
    "Action",
    "ActionType",
    "attach_observed_post_state",
    "gui_act",
    "is_terminal",
    "proposal_envelope",
]
