"""CLI stderr surfacing: member errors verbatim + empty-content warning."""

from __future__ import annotations

import uuid

import pytest
from rich.console import Console

from lab.council import cli
from lab.council.engine import ConsultResult, MemberResult


@pytest.fixture(autouse=True)
def _wide_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    # Force a very wide console so rich never soft-wraps the diagnostic lines
    # (keeps substring assertions robust against terminal width).
    monkeypatch.setattr(cli, "_err", Console(stderr=True, width=100000))


def _result(members: list[MemberResult], *, ok: bool) -> ConsultResult:
    return ConsultResult(
        consultation_id=uuid.uuid4(),
        mode="advise",
        tag="orchestration",
        model_ids=[m.model_id for m in members],
        answer="",
        members=members,
        failed_members=[m.model_id for m in members if not m.ok],
        ok=ok,
    )


def test_failed_member_error_surfaced_verbatim(capsys: pytest.CaptureFixture[str]) -> None:
    err_text = "litellm.BudgetExceededError: 400 ExceededBudget for key council"
    result = _result(
        [
            MemberResult(
                model_id="kimi-k2.6",
                litellm_route="kimi-k2.6-cloud",
                ok=False,
                error=err_text,
            )
        ],
        ok=False,
    )
    cli._surface_member_diagnostics(result)
    err = capsys.readouterr().err
    assert "kimi-k2.6:" in err
    assert "ExceededBudget" in err  # underlying proxy error text, not just "failed"


def test_failed_member_error_truncated(capsys: pytest.CaptureFixture[str]) -> None:
    long_error = "A" * 500 + "TAIL_MARKER"
    result = _result(
        [MemberResult(model_id="m", litellm_route="m-cloud", ok=False, error=long_error)],
        ok=False,
    )
    cli._surface_member_diagnostics(result)
    err = capsys.readouterr().err
    assert "TAIL_MARKER" not in err  # truncated at ~500 chars


def test_empty_content_warning(capsys: pytest.CaptureFixture[str]) -> None:
    result = _result(
        [
            MemberResult(
                model_id="kimi-k2.6",
                litellm_route="kimi-k2.6-cloud",
                ok=True,
                text="   \n",
                tokens_out=400,
                finish_reason="length",
            )
        ],
        ok=True,
    )
    cli._surface_member_diagnostics(result)
    err = capsys.readouterr().err
    assert "kimi-k2.6" in err
    assert "tokens_out=400" in err
    assert "finish_reason=length" in err


def test_nonempty_member_no_warning(capsys: pytest.CaptureFixture[str]) -> None:
    result = _result(
        [
            MemberResult(
                model_id="glm-5.2",
                litellm_route="glm-5.2-cloud",
                ok=True,
                text="a real answer",
                tokens_out=7,
            )
        ],
        ok=True,
    )
    cli._surface_member_diagnostics(result)
    err = capsys.readouterr().err
    assert "warning" not in err
    assert "glm-5.2:" not in err
