"""OSWorld agent adapter that routes lab.bodies.gui_act → OSWorld PromptAgent shape.

OSWorld's runner (``lib_run_single.run_single_example``) expects an agent
object with::

    response, actions = agent.predict(instruction: str, obs: dict) -> tuple[str, list[str]]
    agent.reset(_logger=None, vm_ip=None, **kwargs) -> None

where ``obs`` carries the screenshot bytes (and optionally an a11y tree)
and ``actions`` is a list of pyautogui-style action strings the runner
will execute against the VM. This adapter wires :func:`lab.bodies.gui_act.gui_act`
into that shape: the screenshot is materialized to a temp PNG, passed to
the body, the returned :class:`~lab.bodies.gui_act.Action` is translated
to pyautogui code, and a one-element ``actions`` list is returned.

Pre-reg: ``docs/exp/EXP-050-gui-owl-deploy-smoke.md``.
Upstream contract verified at ``/data/lab/datasets/osworld/mm_agents/agent.py``
class ``PromptAgent`` (cloned 2026-06-19, repo HEAD at that date).
"""

from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path
from typing import Any

from lab.bodies.gui_act.gui_act import Action, gui_act

logger = logging.getLogger(__name__)

# Action space supported by the lab adapter. OSWorld's ``run.py`` accepts
# either ``pyautogui`` or ``computer_13`` — we emit pyautogui code, which
# is the canonical desktop-action surface.
ACTION_SPACE_PYAUTOGUI = "pyautogui"


class GUIOwlOSWorldAgent:
    """Adapter: ``lab.bodies.gui_act`` → OSWorld ``PromptAgent`` shape."""

    # OSWorld inspects this attribute on the agent object.
    action_space = ACTION_SPACE_PYAUTOGUI

    def __init__(
        self,
        *,
        model: str = "gui-owl-7b-bf16",
        seed: int = 0,
        observation_type: str = "screenshot",
    ) -> None:
        if observation_type != "screenshot":
            raise ValueError(
                "GUIOwlOSWorldAgent only supports observation_type='screenshot'; "
                f"got {observation_type!r}. The body grounds against pixel bboxes; "
                "the a11y_tree branch is out of scope for EXP-050."
            )
        self.model = model
        self.seed = seed
        self.observation_type = observation_type
        self._step_count = 0

    def reset(self, _logger: Any | None = None, vm_ip: str | None = None, **_: Any) -> None:
        """Reset per-task state. OSWorld calls this before each task."""
        self._step_count = 0
        if _logger is not None:
            _logger.info("GUIOwlOSWorldAgent reset (vm_ip=%s)", vm_ip)

    def predict(self, instruction: str, obs: dict[str, Any]) -> tuple[str, list[str]]:
        """OSWorld inference: (instruction, obs) → (response_text, [action_code])."""
        self._step_count += 1
        screenshot_bytes = obs.get("screenshot")
        if not screenshot_bytes:
            raise ValueError("obs missing 'screenshot' key")

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(screenshot_bytes)
            screenshot_path = Path(f.name)
        try:
            action = gui_act(
                screenshot_path=screenshot_path,
                instruction=instruction,
                model=self.model,
                seed=self.seed + self._step_count,
            )
        finally:
            screenshot_path.unlink(missing_ok=True)

        pyautogui_code = _action_to_pyautogui(action)
        # Response text echoes the structured Action JSON so OSWorld's
        # logs preserve the auditable verifier_stage round-trip.
        response_json = json.dumps(
            {
                "type": action.type,
                "target_bbox": list(action.target_bbox) if action.target_bbox else None,
                "args": action.args,
                "pyautogui": pyautogui_code,
            }
        )
        return response_json, [pyautogui_code]


def _action_to_pyautogui(action: Action) -> str:
    """Translate a gui_act Action to a single pyautogui code line.

    OSWorld executes the code string with ``exec`` in a sandboxed
    environment with ``pyautogui`` imported.
    """
    if action.type == "click":
        if action.target_bbox is None:
            raise ValueError("click action requires target_bbox")
        cx, cy = _bbox_center(action.target_bbox)
        return f"pyautogui.click({cx}, {cy})"
    if action.type == "type":
        text = action.args.get("text", "")
        if not isinstance(text, str):
            raise ValueError(f"type.text must be str, got {type(text).__name__}")
        if action.target_bbox is not None:
            cx, cy = _bbox_center(action.target_bbox)
            # Two-action: click to focus, then type. OSWorld's runner can
            # accept multi-line codeblocks; emit a sequence.
            escaped = text.replace("\\", "\\\\").replace("'", "\\'")
            return f"pyautogui.click({cx}, {cy}); pyautogui.typewrite('{escaped}', interval=0.02)"
        escaped = text.replace("\\", "\\\\").replace("'", "\\'")
        return f"pyautogui.typewrite('{escaped}', interval=0.02)"
    if action.type == "swipe":
        if action.target_bbox is None:
            raise ValueError("swipe action requires target_bbox (start)")
        end_bbox = action.args.get("end_bbox")
        if not isinstance(end_bbox, list | tuple) or len(end_bbox) != 4:
            raise ValueError("swipe.args.end_bbox must be a 4-tuple")
        sx, sy = _bbox_center(action.target_bbox)
        end_tuple: tuple[int, int, int, int] = (
            int(end_bbox[0]),
            int(end_bbox[1]),
            int(end_bbox[2]),
            int(end_bbox[3]),
        )
        ex, ey = _bbox_center(end_tuple)
        return (
            f"pyautogui.moveTo({sx}, {sy}); "
            f"pyautogui.dragTo({ex}, {ey}, duration=0.5, button='left')"
        )
    if action.type == "key":
        key = action.args.get("key", "")
        if not isinstance(key, str):
            raise ValueError(f"key.key must be str, got {type(key).__name__}")
        # OSWorld desktop keys: normalize common labels into pyautogui names.
        norm = {"enter": "enter", "back": "escape", "home": "winleft"}
        return f"pyautogui.press('{norm.get(key.lower(), key)}')"
    raise ValueError(f"unsupported action type for pyautogui: {action.type!r}")


def _bbox_center(bbox: tuple[int, int, int, int]) -> tuple[int, int]:
    return ((bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2)


__all__ = ["ACTION_SPACE_PYAUTOGUI", "GUIOwlOSWorldAgent"]
