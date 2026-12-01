"""AndroidWorld agent adapter: routes lab.bodies.gui_act → AndroidWorld
``EnvironmentInteractingAgent`` shape.

AndroidWorld's runner (``run.py``, ``minimal_task_runner.py``) drives an
agent via :class:`android_world.agents.base_agent.EnvironmentInteractingAgent`
with::

    result = agent.step(goal: str) -> base_agent.AgentInteractionResult
    agent.reset(go_home: bool = False) -> None

The agent grabs its own observation from the live ``env`` (Android
emulator) inside ``step``. Actions are emitted as
:class:`android_world.env.json_action.JSONAction` instances and applied
via :meth:`env.execute_action`.

This adapter:
1. Pulls the current screenshot from the env's UI state.
2. Routes (screenshot, goal) through :func:`lab.bodies.gui_act.gui_act`.
3. Translates the returned :class:`~lab.bodies.gui_act.Action` to a
   ``JSONAction`` and executes via ``env.execute_action``.
4. Returns an ``AgentInteractionResult`` with the canonical fields.

Pre-reg: ``docs/exp/EXP-050-gui-owl-deploy-smoke.md``.
Upstream contract verified at
``/data/lab/datasets/androidworld/android_world/agents/base_agent.py``
class ``EnvironmentInteractingAgent`` (cloned 2026-06-19).
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lab.bodies.gui_act.gui_act import Action, gui_act

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


def _import_androidworld() -> Any:
    """Lazy import — keeps the lab venv decoupled from android_world
    when consumers only want the OSWorld path."""
    from android_world.agents import base_agent  # type: ignore[import-not-found]
    from android_world.env import json_action  # type: ignore[import-not-found]

    return base_agent, json_action


def make_androidworld_agent(env: Any, *, model: str = "gui-owl-7b-bf16", seed: int = 0) -> Any:
    """Construct a GUI-Owl-driven ``EnvironmentInteractingAgent``.

    The factory exists so this module's import-time cost is zero unless
    a caller actually wires AndroidWorld; the upstream package is large
    and brings several heavyweight transitive deps.
    """
    base_agent, json_action = _import_androidworld()

    class GUIOwlAndroidAgent(base_agent.EnvironmentInteractingAgent):  # type: ignore[misc,name-defined]
        """gui_act-backed AndroidWorld agent."""

        def __init__(self) -> None:
            super().__init__(env=env, name="gui-owl-7b-bf16")
            self._model = model
            self._seed = seed
            self._step_index = 0

        def reset(self, go_home: bool = False) -> None:
            super().reset(go_home=go_home)
            self._step_index = 0

        def step(self, goal: str) -> Any:
            self._step_index += 1
            # Pull current screen pixels from the env's UI state.
            state = self.get_post_transition_state()
            pixels = state.pixels  # numpy HxWx3 uint8 per android_world.env.interface.State
            from PIL import Image as _PILImage

            img = _PILImage.fromarray(pixels)
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                img.save(f.name, format="PNG")
                screenshot_path = Path(f.name)
            try:
                action = gui_act(
                    screenshot_path=screenshot_path,
                    instruction=goal,
                    model=self._model,
                    seed=self._seed + self._step_index,
                )
            finally:
                screenshot_path.unlink(missing_ok=True)

            j_action = _action_to_jsonaction(action, json_action)
            self.env.execute_action(j_action)
            return base_agent.AgentInteractionResult(
                done=False,
                data={
                    "step": self._step_index,
                    "gui_act_action_type": action.type,
                    "gui_act_target_bbox": (
                        list(action.target_bbox) if action.target_bbox else None
                    ),
                    "json_action": str(j_action),
                },
            )

    return GUIOwlAndroidAgent()


def _action_to_jsonaction(action: Action, json_action_mod: Any) -> Any:
    """Translate a gui_act Action to AndroidWorld JSONAction."""
    if action.type == "click":
        if action.target_bbox is None:
            raise ValueError("click action requires target_bbox")
        cx, cy = _bbox_center(action.target_bbox)
        return json_action_mod.JSONAction(action_type="click", x=cx, y=cy)
    if action.type == "type":
        text = action.args.get("text", "")
        if not isinstance(text, str):
            raise ValueError(f"type.text must be str, got {type(text).__name__}")
        if action.target_bbox is not None:
            cx, cy = _bbox_center(action.target_bbox)
            # AndroidWorld type expects (x, y) for the input field anchor.
            return json_action_mod.JSONAction(action_type="input_text", x=cx, y=cy, text=text)
        return json_action_mod.JSONAction(action_type="input_text", text=text)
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
        # AndroidWorld swipe direction is enum-ish; we approximate via
        # axis dominance. For non-cardinal swipes the runner falls back
        # to a generic drag.
        dx, dy = ex - sx, ey - sy
        if abs(dx) > abs(dy):
            direction = "right" if dx > 0 else "left"
        else:
            direction = "down" if dy > 0 else "up"
        return json_action_mod.JSONAction(
            action_type="scroll",
            x=sx,
            y=sy,
            direction=direction,
        )
    if action.type == "key":
        key = action.args.get("key", "")
        if not isinstance(key, str):
            raise ValueError(f"key.key must be str, got {type(key).__name__}")
        norm = {"enter": "KEYCODE_ENTER", "back": "KEYCODE_BACK", "home": "KEYCODE_HOME"}
        return json_action_mod.JSONAction(
            action_type="keyboard_enter" if key.lower() == "enter" else "keyboard",
            keycode=norm.get(key.lower(), key.upper()),
        )
    raise ValueError(f"unsupported action type for AndroidWorld: {action.type!r}")


def _bbox_center(bbox: tuple[int, int, int, int]) -> tuple[int, int]:
    return ((bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2)


__all__ = ["make_androidworld_agent"]
