"""CF-04 (2026-07-16) — query-rewrite production certification gate.

The ADR-047 value gate (EXP-057) is a scheduled GPU run that has not executed,
so no rewrite mode is certified. These tests pin the CF-04 contract:

* ``make_rewriter`` returns the no-op ``RawRewriter`` for ``raw`` (fail-closed).
* Selecting an uncertified mode (``hyde`` / ``multi_query``) on the production
  path is **refused** with :class:`RewriterModeNotCertified` — including via the
  ``LAB_RAG_QUERY_REWRITE_MODE`` env flag, so a "default-off-but-callable" flag
  cannot silently enable an uncertified mode.
* The EXP-057 measurement escape hatch (``allow_uncertified=True``) still
  constructs the rewrite classes so the value gate can measure them.
* Unknown/misspelled modes still fall back to ``raw`` (a typo must not crash the
  hot path, and must not be treated as an opt-in).
* Certification provenance is stamped onto every ``RewriteResult`` so context
  evidence records whether a result came from a certified mode.
"""

from __future__ import annotations

import pytest

from lab.rag.query_rewrite import (
    CERTIFIED_MODES,
    UNCERTIFIED_KILL_REASON,
    HyDERewriter,
    MultiQueryRewriter,
    RawRewriter,
    RewriterModeNotCertified,
    make_rewriter,
    uncertified_modes,
)


def test_only_raw_is_certified() -> None:
    assert set(CERTIFIED_MODES) == {"raw"}
    assert set(uncertified_modes()) == {"hyde", "multi_query"}


def test_make_rewriter_raw_is_fail_closed() -> None:
    r = make_rewriter("raw")
    assert isinstance(r, RawRewriter)
    result = r.rewrite("what is a payment loop")
    assert result.queries == ["what is a payment loop"]
    assert result.mode == "raw"
    assert result.extra["mode_certified"] is True
    assert "kill_reason" not in result.extra


@pytest.mark.parametrize("mode", ["hyde", "multi_query"])
def test_make_rewriter_refuses_uncertified_mode(mode: str) -> None:
    with pytest.raises(RewriterModeNotCertified) as exc:
        make_rewriter(mode)
    assert exc.value.mode == mode
    assert exc.value.reason == UNCERTIFIED_KILL_REASON
    assert "EXP-057" in str(exc.value)


def test_env_flag_selecting_uncertified_mode_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A "default-off-but-callable" flag is not off: flipping the env var to an
    # uncertified mode must hard-refuse, not silently run.
    monkeypatch.setenv("LAB_RAG_QUERY_REWRITE_MODE", "hyde")
    with pytest.raises(RewriterModeNotCertified):
        make_rewriter()


def test_allow_uncertified_escape_hatch_constructs_the_classes() -> None:
    # The only sanctioned path to an uncertified mode: an EXP-057 driver.
    assert isinstance(make_rewriter("hyde", allow_uncertified=True), HyDERewriter)
    assert isinstance(make_rewriter("multi_query", allow_uncertified=True), MultiQueryRewriter)


def test_unknown_mode_falls_back_to_raw_not_refused() -> None:
    # A misspelling is not a deliberate opt-in; raw is the safe landing and the
    # hot path must not crash.
    r = make_rewriter("hydee")
    assert isinstance(r, RawRewriter)


def test_uncertified_result_carries_kill_reason_in_provenance() -> None:
    # Provenance is preserved for the day a mode IS certified: a directly-built
    # (escape-hatch) uncertified rewriter stamps mode_certified=False + the
    # kill-reason onto its RewriteResult, degrading to [query] with no llm.
    r = make_rewriter("hyde", allow_uncertified=True)
    result = r.rewrite("prove the lemma")
    assert result.mode == "hyde"
    assert result.extra["mode_certified"] is False
    assert result.extra["kill_reason"] == UNCERTIFIED_KILL_REASON
    # No llm injected -> HyDE degrades to the raw query, never raising.
    assert result.queries == ["prove the lemma"]
    assert result.failed is True
