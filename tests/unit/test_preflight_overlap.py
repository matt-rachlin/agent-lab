"""Pins the preflight dataset-overlap gate per 2026-06-15 audit P4.3."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "preflight_dataset_overlap.py"


def _make_train_mix(tmp_path: Path, slugs: list[str]) -> Path:
    p = tmp_path / "train_mix.jsonl"
    with p.open("w") as f:
        for slug in slugs:
            f.write(
                json.dumps(
                    {
                        "task_id": slug,
                        "messages": [
                            {"role": "user", "content": f"do {slug}"},
                            {"role": "assistant", "content": f"answer for {slug}"},
                        ],
                    }
                )
                + "\n"
            )
    return p


def _make_suite(tmp_path: Path, slugs: list[str]) -> Path:
    p = tmp_path / "suite.yaml"
    body = "tasks:\n" + "\n".join(f"  - slug: {s}\n    input: prompt-{s}" for s in slugs)
    p.write_text(body)
    return p


def _run(*args: str, report: Path | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPT), *args]
    if report is not None:
        cmd += ["--report", str(report)]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def test_no_overlap_exit_0(tmp_path: Path) -> None:
    train = _make_train_mix(tmp_path, ["task-a", "task-b"])
    eval_ = _make_suite(tmp_path, ["task-c", "task-d"])
    report = tmp_path / "overlap.json"
    result = _run("--eval-suite", str(eval_), "--train-mix", str(train), report=report)
    assert result.returncode == 0, result.stderr
    data = json.loads(report.read_text())
    assert data["slug_overlap"]["count"] == 0
    assert data["prompt_hash_overlap"]["count"] == 0
    assert data["thirteen_gram_jaccard"]["over_threshold_count"] == 0


def test_slug_overlap_exit_1(tmp_path: Path) -> None:
    train = _make_train_mix(tmp_path, ["task-a", "task-b"])
    eval_ = _make_suite(tmp_path, ["task-a", "task-c"])
    report = tmp_path / "overlap.json"
    result = _run("--eval-suite", str(eval_), "--train-mix", str(train), report=report)
    assert result.returncode == 1
    data = json.loads(report.read_text())
    assert data["slug_overlap"]["count"] == 1
    assert "task-a" in data["slug_overlap"]["slugs"]


def test_prompt_hash_overlap_exit_1(tmp_path: Path) -> None:
    # Build a train mix whose user prompt EXACTLY matches a suite task prompt.
    p_train = tmp_path / "train_mix.jsonl"
    with p_train.open("w") as f:
        f.write(
            json.dumps(
                {
                    "messages": [
                        {"role": "user", "content": "  Compute the median latency.  "},
                        {"role": "assistant", "content": "ok"},
                    ]
                }
            )
            + "\n"
        )
    p_suite = tmp_path / "suite.yaml"
    p_suite.write_text("tasks:\n  - slug: latency-median\n    input: Compute the median latency.\n")
    report = tmp_path / "overlap.json"
    result = _run("--eval-suite", str(p_suite), "--train-mix", str(p_train), report=report)
    assert result.returncode == 1
    data = json.loads(report.read_text())
    assert data["prompt_hash_overlap"]["count"] == 1


HARD_SUITE = Path(__file__).resolve().parents[2] / "tasks" / "pbs-agent-hard-v0.1"
# NOTE: TRAIN_MIX/TRAJ_STATS live under /data/lab/ft (box-only FT data, not in
# the repo). The skipif below gates on .exists(), so these tests skip cleanly
# off-box; the paths can't be repo-derived because the data isn't committed.
TRAIN_MIX = Path("/data/lab/ft/data/train_mix.jsonl")
TRAJ_STATS = Path("/data/lab/ft/data/lab_trajectories.stats.json")


@pytest.mark.skipif(
    not (HARD_SUITE.exists() and TRAIN_MIX.exists() and TRAJ_STATS.exists()),
    reason="Real FT data not present in this checkout.",
)
@pytest.mark.xdist_group("preflight_overlap_heavy")
def test_pbs_agent_hard_overlap(tmp_path: Path) -> None:
    """Real fixture: confirm the script detects the 32/32 hard-suite overlap."""
    report = tmp_path / "overlap.json"
    result = _run(
        "--eval-suite",
        str(HARD_SUITE),
        "--train-mix",
        str(TRAIN_MIX),
        "--trajectories-stats",
        str(TRAJ_STATS),
        report=report,
    )
    assert result.returncode == 1, result.stderr
    data = json.loads(report.read_text())
    assert data["slug_overlap"]["count"] == 32
    assert data["slug_overlap"]["ratio"] == "32/32"


HELD_SUITE = Path(__file__).resolve().parents[2] / "tasks" / "pbs-agent-rag-held-v0.1"


@pytest.mark.skipif(
    not (HELD_SUITE.exists() and TRAIN_MIX.exists() and TRAJ_STATS.exists()),
    reason="Real FT data not present in this checkout.",
)
@pytest.mark.xdist_group("preflight_overlap_heavy")
def test_pbs_agent_rag_held_clean(tmp_path: Path) -> None:
    """Real fixture: confirm held-out RAG suite reports zero slug overlap."""
    report = tmp_path / "overlap.json"
    result = _run(
        "--eval-suite",
        str(HELD_SUITE),
        "--train-mix",
        str(TRAIN_MIX),
        "--trajectories-stats",
        str(TRAJ_STATS),
        report=report,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(report.read_text())
    assert data["slug_overlap"]["count"] == 0
