"""Append-only JSONL recording for GUI actions and their screenshots."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from os import PathLike
from pathlib import Path
from typing import cast

from lab.bodies.gui_act.gui_act import VALID_ACTIONS, Action, ActionType

JsonRecord = dict[str, object]


class ActionRecorder:
    """Append GUI action steps to a JSON Lines file."""

    def __init__(self, path: str | PathLike[str]) -> None:
        self.path = Path(path)

    def record(
        self,
        action: Action | None,
        screenshot_path: str | PathLike[str] | None = None,
        note: str = "",
    ) -> None:
        """Append one action step; ``None`` records a failed parse."""
        action_data: JsonRecord | None
        if action is None:
            action_data = None
        else:
            action_data = {
                "type": action.type,
                "target_bbox": list(action.target_bbox) if action.target_bbox is not None else None,
                "args": action.args,
            }
        record: JsonRecord = {
            "action": action_data,
            "screenshot_path": str(screenshot_path) if screenshot_path is not None else None,
            "note": note,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")


def load_recording(path: str | PathLike[str]) -> list[JsonRecord]:
    """Load JSON object records from a JSONL recording."""
    records: list[JsonRecord] = []
    with Path(path).open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            raw: object = json.loads(line)
            if not isinstance(raw, dict) or not all(isinstance(key, str) for key in raw):
                raise ValueError(f"recording line {line_number} is not a JSON object")
            records.append(cast("JsonRecord", raw))
    return records


def _to_action(raw: object) -> Action | None:
    if not isinstance(raw, Mapping):
        return None
    raw_type = raw.get("type")
    if raw_type not in VALID_ACTIONS:
        return None

    bbox_raw = raw.get("target_bbox")
    bbox: tuple[int, int, int, int] | None
    if bbox_raw is None:
        bbox = None
    elif (
        isinstance(bbox_raw, list | tuple)
        and len(bbox_raw) == 4
        and all(isinstance(value, int) for value in bbox_raw)
    ):
        bbox = (bbox_raw[0], bbox_raw[1], bbox_raw[2], bbox_raw[3])
    else:
        return None

    args_raw = raw.get("args", {})
    if not isinstance(args_raw, dict) or not all(isinstance(key, str) for key in args_raw):
        return None
    return Action(
        type=cast("ActionType", raw_type),
        target_bbox=bbox,
        args=cast("dict[str, object]", args_raw),
    )


def to_actions(recording: Sequence[Mapping[str, object]]) -> list[Action | None]:
    """Reconstruct actions (including failed-parse ``None`` steps) from records."""
    return [_to_action(record.get("action")) for record in recording]


__all__ = ["ActionRecorder", "load_recording", "to_actions"]
