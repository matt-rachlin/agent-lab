"""Unit tests for `lab.bodies.research_fanout` (fan-out + reduce body)."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies._archive.research_fanout.fanout_body import (
    FanoutAnswer,
    _merge_researchers,
    fanout_answer,
)


def _researcher_output(
    rid: str,
    *,
    answer: str = "researcher answer",
    citations: list[str] | None = None,
    tool_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "source_researcher_id": rid,
        "researcher_model": "stub",
        "answer": answer,
        "citations": citations or ["https://a"],
        "tool_results": tool_results
        or [
            {
                "name": "fetch_url",
                "args": {"url": "https://a"},
                "result": {"status": 200, "text": "x"},
            }
        ],
        "tool_calls": 2,
        "stop": "stop",
    }


# ---------------------------------------------------------------------------
# _merge_researchers — happy path
# ---------------------------------------------------------------------------


def test_merge_three_clean_researchers() -> None:
    fanout = {
        "researchers": [
            _researcher_output("r0", answer="short", citations=["https://a"]),
            _researcher_output(
                "r1",
                answer="this is much longer than the other answers",
                citations=["https://a", "https://b"],
            ),
            _researcher_output("r2", answer="med length", citations=["https://a"]),
        ]
    }
    merged = _merge_researchers(fanout)
    # Longest answer wins.
    assert merged["answer"] == "this is much longer than the other answers"
    # Citations deduped + ordered by first appearance.
    assert merged["citations"] == ["https://a", "https://b"]
    # tool_results tagged with source_researcher_id.
    assert all("source_researcher_id" in tr for tr in merged["tool_results"])
    rids = {tr["source_researcher_id"] for tr in merged["tool_results"]}
    assert rids == {"r0", "r1", "r2"}


def test_merge_flags_inter_researcher_disagreement() -> None:
    fanout = {
        "researchers": [
            _researcher_output("r0", citations=["https://a"]),
            _researcher_output("r1", citations=["https://a", "https://b"]),
            _researcher_output("r2", citations=["https://a"]),
        ]
    }
    merged = _merge_researchers(fanout)
    disagreement = merged["inter_researcher_disagreement"]
    # https://b is cited only by r1.
    bs = [d for d in disagreement if d["url"] == "https://b"]
    assert len(bs) == 1
    assert bs[0]["cited_by"] == ["r1"]
    assert bs[0]["missed_by"] == ["r0", "r2"]
    # https://a is cited by ALL three → no disagreement entry for it.
    as_ = [d for d in disagreement if d["url"] == "https://a"]
    assert as_ == []


def test_merge_tolerates_one_researcher_failing() -> None:
    fanout = {
        "researchers": [
            _researcher_output("r0", citations=["https://a"]),
            {"source_researcher_id": "r1", "error": "rate-limited"},
            _researcher_output("r2", citations=["https://b"]),
        ]
    }
    merged = _merge_researchers(fanout)
    # Two successful researchers; the failed one is excluded from
    # citations / tool_results / disagreement calcs.
    assert set(merged["citations"]) == {"https://a", "https://b"}


def test_merge_raises_when_all_researchers_fail() -> None:
    fanout = {
        "researchers": [
            {"source_researcher_id": "r0", "error": "boom"},
            {"source_researcher_id": "r1", "error": "boom"},
        ]
    }
    with pytest.raises(RuntimeError, match="all 2 researchers failed"):
        _merge_researchers(fanout)


# ---------------------------------------------------------------------------
# fanout_answer end-to-end (synthesize + verify monkeypatched)
# ---------------------------------------------------------------------------


def _synthesize_stub(answer: str, url: str) -> Any:
    def _stub(**kwargs: Any) -> dict[str, Any]:
        return {
            "answer": answer,
            "citations": [url],
            "tool_results": [
                {
                    "name": "fetch_url",
                    "args": {"url": url},
                    "result": {"status": 200, "text": "ok"},
                }
            ],
            "tool_calls": 2,
            "stop": "stop",
        }

    return _stub


def _verify_stub(*, captured: dict[str, Any] | None = None) -> Any:
    def _stub(**kwargs: Any) -> dict[str, Any]:
        if captured is not None:
            captured["verify_kwargs"] = kwargs
        return {
            "verified_answer": "verified prose",
            "verified_citations": ["https://x"],
            "deviation_signals": [],
            "verification_tool_calls": 3,
            "stop": "stop",
        }

    return _stub


def test_fanout_answer_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.bodies.research_fanout.fanout_body.synthesize",
        _synthesize_stub("researcher answer", "https://x"),
    )
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        "lab.bodies.research_fanout.fanout_body.verify",
        _verify_stub(captured=captured),
    )
    out = fanout_answer(question="Q", n_researchers=3, max_workers=2)
    assert isinstance(out, FanoutAnswer)
    assert out.pipeline_ok is True
    assert out.n_researchers == 3
    # Verifier saw the merged dict (provenance-tagged tool_results).
    merged_in = captured["verify_kwargs"]["researcher_output"]
    assert len(merged_in["tool_results"]) == 3
    assert all("source_researcher_id" in tr for tr in merged_in["tool_results"])
    # Final answer comes from verifier.
    assert out.answer == "verified prose"
    assert out.citations == ["https://x"]


def test_fanout_answer_routes_per_researcher_models(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_models: list[str] = []

    def _capture_synthesize(**kwargs: Any) -> dict[str, Any]:
        seen_models.append(kwargs["model"])
        return {
            "answer": f"answer-from-{kwargs['model']}",
            "citations": [f"https://{kwargs['model']}"],
            "tool_results": [],
            "tool_calls": 1,
            "stop": "stop",
        }

    monkeypatch.setattr("lab.bodies.research_fanout.fanout_body.synthesize", _capture_synthesize)
    monkeypatch.setattr("lab.bodies.research_fanout.fanout_body.verify", _verify_stub())
    fanout_answer(
        question="Q",
        researcher_models=["glm-5.1-cloud", "kimi-k2.6-cloud"],
        max_workers=2,
    )
    assert set(seen_models) == {"glm-5.1-cloud", "kimi-k2.6-cloud"}


def test_fanout_answer_all_researchers_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("upstream 500")

    monkeypatch.setattr("lab.bodies.research_fanout.fanout_body.synthesize", _boom)
    monkeypatch.setattr("lab.bodies.research_fanout.fanout_body.verify", _verify_stub())
    out = fanout_answer(question="Q", n_researchers=2, max_workers=2)
    assert out.pipeline_ok is False
    assert out.error_stage == "merge"
    assert "all 2 researchers failed" in (out.error or "")
