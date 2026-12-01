"""Ingest + validate + render a user's own data into an SFT training file.

The "your own data" surface: a user hands the pipeline a JSONL of their tasks /
messages / preferences. This module accepts three shapes and normalizes them to
the ``{messages_json, tools_json}`` row shape the training step renders through
the base tokenizer's chat template (the FT-TOOLCALL-001 on-disk format):

1. **Native lab shape** — ``{"messages_json": "...", "tools_json": "..."}`` (the
   ``build_mix.py`` output; passed through untouched after a JSON-parse check).
2. **Chat shape** — ``{"messages": [{"role": ..., "content": ...}], "tools": [...]}``
   — the natural export of a chat log; ``tools`` optional.
3. **Prompt/completion shape** — ``{"prompt": "...", "completion": "..."}`` —
   the simplest "instruction → answer" export; wrapped into a user+assistant pair.

Validation is strict-but-honest: every row must yield at least one assistant
turn (otherwise train-on-responses-only masks the whole example → zero-loss
noise), roles must be known, and content must be a string. Rejected rows are
reported with their index and reason rather than silently dropped, so a user
sees exactly what in their export the pipeline could not use.

The normalized file is content-addressed by SHA-256 (streamed) for provenance;
the digest lands in the ``models`` registry row + the MLflow run.

Pure stdlib — no torch, no tokenizer import; safe in the gate venv. The chat
*template* rendering (tokenizer-dependent) happens in the training step; here we
only guarantee the rows are well-formed and carry a trainable assistant turn.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "DatasetError",
    "DatasetStats",
    "normalize_dataset",
    "sha256_file",
    "validate_dataset",
]

_KNOWN_ROLES = frozenset({"system", "user", "assistant", "tool"})


class DatasetError(ValueError):
    """A user dataset row (or the file) could not be used for training."""


@dataclass(frozen=True)
class DatasetStats:
    """Summary of a validated/normalized dataset."""

    n_rows: int
    n_with_tools: int
    n_assistant_turns: int
    sha256: str
    rejected: list[tuple[int, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "n_rows": self.n_rows,
            "n_with_tools": self.n_with_tools,
            "n_assistant_turns": self.n_assistant_turns,
            "sha256": self.sha256,
            "n_rejected": len(self.rejected),
        }


def sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    """Stream the SHA-256 of ``path`` (large files are not read into RAM)."""
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def _coerce_row(raw: dict[str, Any], idx: int) -> tuple[list[dict[str, Any]], list[Any]]:
    """Return ``(messages, tools)`` for one input row, whatever shape it arrived in.

    Raises :class:`DatasetError` (carrying the row index) on an unusable row.
    """
    # Shape 1: native {messages_json, tools_json}
    if "messages_json" in raw:
        try:
            messages = json.loads(raw["messages_json"])
            tools = json.loads(raw.get("tools_json") or "[]")
        except (TypeError, json.JSONDecodeError) as exc:
            raise DatasetError(
                f"row {idx}: messages_json/tools_json is not valid JSON: {exc}"
            ) from exc
    # Shape 2: {messages, tools?}
    elif "messages" in raw:
        messages = raw["messages"]
        tools = raw.get("tools") or []
    # Shape 3: {prompt, completion}
    elif "prompt" in raw and "completion" in raw:
        messages = [
            {"role": "user", "content": str(raw["prompt"])},
            {"role": "assistant", "content": str(raw["completion"])},
        ]
        tools = raw.get("tools") or []
    else:
        raise DatasetError(
            f"row {idx}: unrecognized shape — need one of "
            "{messages_json,...} | {messages,...} | {prompt,completion}"
        )

    # A no-tools row commonly encodes tools as JSON ``null`` (the lab's own
    # build_mix.py writes ``tools_json="null"``) or an absent key — both are a
    # valid "no tools" signal, not a malformed row. Coerce to [] before the check.
    if tools is None:
        tools = []
    if not isinstance(messages, list) or not messages:
        raise DatasetError(f"row {idx}: 'messages' must be a non-empty list")
    if not isinstance(tools, list):
        raise DatasetError(f"row {idx}: 'tools' must be a list")

    n_assistant = 0
    for m in messages:
        if not isinstance(m, dict):
            raise DatasetError(f"row {idx}: each message must be an object, got {type(m)}")
        role = m.get("role")
        if role not in _KNOWN_ROLES:
            raise DatasetError(
                f"row {idx}: unknown role {role!r} (allowed: {sorted(_KNOWN_ROLES)})"
            )
        # content may be absent for an assistant turn that is pure tool_calls.
        content = m.get("content")
        if content is not None and not isinstance(content, str):
            raise DatasetError(f"row {idx}: message content must be a string or absent")
        if role == "assistant":
            n_assistant += 1
    if n_assistant == 0:
        raise DatasetError(
            f"row {idx}: no assistant turn — train-on-responses-only would mask the "
            "whole example (zero-loss). Every training row needs an assistant reply."
        )
    return messages, tools


def validate_dataset(path: Path | str, *, strict: bool = False) -> DatasetStats:
    """Validate a user dataset without writing anything.

    Args:
        path: the input JSONL.
        strict: when True, any rejected row raises; otherwise rejected rows are
            collected into :attr:`DatasetStats.rejected` and reporting continues.

    Returns:
        :class:`DatasetStats` (``sha256`` is of the *input* file here).
    """
    path = Path(path)
    if not path.is_file():
        raise DatasetError(f"dataset not found: {path}")
    n_rows = n_tools = n_assistant = 0
    rejected: list[tuple[int, str]] = []
    with path.open(encoding="utf-8") as fh:
        for idx, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
                messages, tools = _coerce_row(raw, idx)
            except (json.JSONDecodeError, DatasetError) as exc:
                if strict:
                    raise DatasetError(str(exc)) from exc
                rejected.append((idx, str(exc)))
                continue
            n_rows += 1
            if tools:
                n_tools += 1
            n_assistant += sum(1 for m in messages if m.get("role") == "assistant")
    if n_rows == 0:
        raise DatasetError(f"{path}: no usable rows ({len(rejected)} rejected)")
    return DatasetStats(
        n_rows=n_rows,
        n_with_tools=n_tools,
        n_assistant_turns=n_assistant,
        sha256=sha256_file(path),
        rejected=rejected,
    )


def normalize_dataset(
    path: Path | str,
    out_path: Path | str,
    *,
    strict: bool = False,
) -> DatasetStats:
    """Validate + write the normalized ``{messages_json, tools_json}`` JSONL.

    The output is the exact on-disk shape the training step's ``load_dataset``
    + ``apply_chat_template`` expects. Returns stats whose ``sha256`` is of the
    *normalized output* (the digest recorded for provenance).
    """
    path = Path(path)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n_rows = n_tools = n_assistant = 0
    rejected: list[tuple[int, str]] = []
    with path.open(encoding="utf-8") as fin, out_path.open("w", encoding="utf-8") as fout:
        for idx, line in enumerate(fin):
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
                messages, tools = _coerce_row(raw, idx)
            except (json.JSONDecodeError, DatasetError) as exc:
                if strict:
                    raise DatasetError(str(exc)) from exc
                rejected.append((idx, str(exc)))
                continue
            fout.write(
                json.dumps(
                    {
                        "messages_json": json.dumps(messages, ensure_ascii=False),
                        "tools_json": json.dumps(tools, ensure_ascii=False),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            n_rows += 1
            if tools:
                n_tools += 1
            n_assistant += sum(1 for m in messages if m.get("role") == "assistant")
    if n_rows == 0:
        raise DatasetError(f"{path}: no usable rows to normalize ({len(rejected)} rejected)")
    return DatasetStats(
        n_rows=n_rows,
        n_with_tools=n_tools,
        n_assistant_turns=n_assistant,
        sha256=sha256_file(out_path),
        rejected=rejected,
    )
