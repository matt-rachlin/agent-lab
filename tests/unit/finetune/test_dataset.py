"""Unit tests for lab.finetune.dataset — the three-shape ingestion + validation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lab.finetune.dataset import DatasetError, normalize_dataset, validate_dataset


def _write(path: Path, rows: list[dict[str, object]]) -> Path:
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


def test_accepts_three_shapes(tmp_path: Path) -> None:
    src = _write(
        tmp_path / "in.jsonl",
        [
            {  # native
                "messages_json": json.dumps(
                    [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hey"}]
                ),
                "tools_json": "[]",
            },
            {  # chat
                "messages": [
                    {"role": "user", "content": "q"},
                    {"role": "assistant", "content": "a"},
                ]
            },
            {"prompt": "p", "completion": "c"},  # prompt/completion
        ],
    )
    out = tmp_path / "out.jsonl"
    stats = normalize_dataset(src, out)
    assert stats.n_rows == 3
    assert stats.n_assistant_turns == 3
    # Output is the native shape for every row.
    for line in out.read_text().splitlines():
        obj = json.loads(line)
        assert set(obj) == {"messages_json", "tools_json"}
        json.loads(obj["messages_json"])  # parseable


def test_row_with_no_assistant_turn_is_rejected_strict(tmp_path: Path) -> None:
    src = _write(tmp_path / "in.jsonl", [{"messages": [{"role": "user", "content": "only user"}]}])
    with pytest.raises(DatasetError, match="no assistant turn"):
        validate_dataset(src, strict=True)


def test_no_usable_rows_raises(tmp_path: Path) -> None:
    src = _write(tmp_path / "in.jsonl", [{"messages": [{"role": "user", "content": "x"}]}])
    with pytest.raises(DatasetError, match="no usable rows"):
        validate_dataset(src)


def test_strict_raises_on_bad_row(tmp_path: Path) -> None:
    src = _write(tmp_path / "in.jsonl", [{"prompt": "p", "completion": "c"}, {"garbage": 1}])
    with pytest.raises(DatasetError, match="unrecognized shape"):
        validate_dataset(src, strict=True)


def test_nonstrict_collects_rejections(tmp_path: Path) -> None:
    src = _write(
        tmp_path / "in.jsonl",
        [{"prompt": "p", "completion": "c"}, {"garbage": 1}],
    )
    stats = validate_dataset(src)
    assert stats.n_rows == 1
    assert len(stats.rejected) == 1
    assert stats.rejected[0][0] == 1  # row index 1 rejected


def test_tools_preserved(tmp_path: Path) -> None:
    tool = {"type": "function", "function": {"name": "f", "parameters": {}}}
    src = _write(
        tmp_path / "in.jsonl",
        [
            {
                "messages": [
                    {"role": "user", "content": "u"},
                    {"role": "assistant", "content": "a"},
                ],
                "tools": [tool],
            }
        ],
    )
    out = tmp_path / "out.jsonl"
    stats = normalize_dataset(src, out)
    assert stats.n_with_tools == 1
    obj = json.loads(out.read_text().splitlines()[0])
    assert json.loads(obj["tools_json"]) == [tool]


def test_native_null_tools_json_is_no_tools_not_a_reject(tmp_path: Path) -> None:
    # The lab's build_mix.py writes tools_json="null" for no-tool rows — must be
    # accepted as "no tools", not rejected as malformed (regression on real data).
    src = _write(
        tmp_path / "in.jsonl",
        [
            {
                "messages_json": json.dumps(
                    [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "yo"}]
                ),
                "tools_json": "null",
            }
        ],
    )
    stats = validate_dataset(src, strict=True)
    assert stats.n_rows == 1
    assert stats.n_with_tools == 0


def test_sha256_is_of_normalized_output(tmp_path: Path) -> None:
    src = _write(tmp_path / "in.jsonl", [{"prompt": "p", "completion": "c"}])
    out = tmp_path / "out.jsonl"
    stats = normalize_dataset(src, out)
    import hashlib

    assert stats.sha256 == hashlib.sha256(out.read_bytes()).hexdigest()
