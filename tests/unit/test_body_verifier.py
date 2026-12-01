"""Unit tests for `lab.bodies.verifier` (EXP-018 Stage 2).

Covers the read-only `quote` helper, `link_check` (network mocked), the
closure-factory `verification_tools`, and `verify()` end-to-end with
`run_agent` mocked. No GPU, no network, no live LLM.

NOTE: name is `test_body_verifier` to disambiguate from `test_verifier.py`,
which tests ADR-008's adversarial-verdict verifier in `lab.platform.verifier`
(unrelated module that shares the noun).
"""

from __future__ import annotations

from typing import Any

import httpx

from lab.bodies.verifier.tools import (
    _make_quote_impl,
    _quote_against,
    link_check,
    verification_tools,
)
from lab.bodies.verifier.verifier import (
    _apply_min_output_gate,
    _deviation_signals,
    _serialize_researcher_output,
    _split_verification_note,
    _verified_citations,
    verify,
)
from lab.platform.agent_runtime import AgentResult

# ---------------------------------------------------------------------------
# _quote_against
# ---------------------------------------------------------------------------

_SAMPLE_TOOL_RESULTS = [
    {
        "name": "fetch_url",
        "args": {"url": "https://example.com/a"},
        "result": {"status": 200, "text": "The quick brown fox jumps."},
    },
    {
        "name": "fetch_url",
        "args": {"url": "https://dead.example/z"},
        "result": {"status": 0, "error": "timeout", "text": ""},
    },
    {
        "name": "web_search",
        "args": {"query": "fox"},
        "result": {"results": []},
    },
]


def test_quote_finds_substring_case_insensitively() -> None:
    r = _quote_against(_SAMPLE_TOOL_RESULTS, "https://example.com/a", "BROWN FOX")
    assert r["ok"] is True
    assert "brown fox" in r["page_excerpt"].lower()
    assert r["error"] is None


def test_quote_misses_substring() -> None:
    r = _quote_against(_SAMPLE_TOOL_RESULTS, "https://example.com/a", "purple elephant")
    assert r["ok"] is False
    assert r["error"] == "substring not in fetched page text"


def test_quote_rejects_failed_fetch() -> None:
    r = _quote_against(_SAMPLE_TOOL_RESULTS, "https://dead.example/z", "anything")
    assert r["ok"] is False
    assert "not in researcher tool_results" in (r["error"] or "")


def test_quote_rejects_unfetched_url() -> None:
    r = _quote_against(_SAMPLE_TOOL_RESULTS, "https://never.fetched.example/q", "any")
    assert r["ok"] is False


def test_quote_requires_both_url_and_substring() -> None:
    assert _quote_against(_SAMPLE_TOOL_RESULTS, "", "x")["ok"] is False
    assert _quote_against(_SAMPLE_TOOL_RESULTS, "https://x", "")["ok"] is False


# ---------------------------------------------------------------------------
# verification_tools (closure factory)
# ---------------------------------------------------------------------------


def test_verification_tools_quote_closes_over_researcher_output() -> None:
    tools = verification_tools({"tool_results": _SAMPLE_TOOL_RESULTS})
    assert [t.name for t in tools] == ["quote", "link_check"]
    side_effects = {t.name: t.side_effect for t in tools}
    assert side_effects == {"quote": "read", "link_check": "external_read"}
    quote = next(t for t in tools if t.name == "quote")
    assert quote.impl(url="https://example.com/a", substring="brown fox")["ok"] is True
    assert quote.impl(url="https://example.com/a", substring="nothing")["ok"] is False


def test_verification_tools_empty_researcher_output() -> None:
    tools = verification_tools({})
    quote = next(t for t in tools if t.name == "quote")
    assert quote.impl(url="https://x", substring="y")["ok"] is False


def test_make_quote_impl_accepts_extra_kwargs() -> None:
    """Runtime dispatch may pass extra kwargs; the impl tolerates them."""
    fn = _make_quote_impl(_SAMPLE_TOOL_RESULTS)
    assert fn(url="https://example.com/a", substring="brown fox", noise="x")["ok"] is True


# ---------------------------------------------------------------------------
# link_check (HTTP mocked / SSRF guard)
# ---------------------------------------------------------------------------


def test_link_check_rejects_bad_scheme() -> None:
    r = link_check(url="ftp://example.com")
    assert r["ok"] is False


def test_link_check_rejects_empty_url() -> None:
    r = link_check(url="")
    assert r["ok"] is False


def test_link_check_blocks_loopback() -> None:
    r = link_check(url="http://127.0.0.1/")
    assert r["ok"] is False
    assert "SSRF" in (r["error"] or "")


def test_link_check_ok_when_status_in_fetch_ok(monkeypatch: Any) -> None:
    """Patch _is_public_host + httpx.stream so the GET 'returns' 200."""

    class _FakeStream:
        status_code = 200

        def __enter__(self) -> _FakeStream:
            return self

        def __exit__(self, *exc: Any) -> None:
            pass

    monkeypatch.setattr("lab.bodies.verifier.tools._is_public_host", lambda host: True)
    monkeypatch.setattr("lab.bodies.verifier.tools.httpx.stream", lambda *a, **kw: _FakeStream())
    r = link_check(url="https://example.com/")
    assert r["ok"] is True
    assert r["status_code"] == 200


def test_link_check_records_network_error(monkeypatch: Any) -> None:
    def _boom(*a: Any, **kw: Any) -> None:
        raise httpx.ConnectError("nope")

    monkeypatch.setattr("lab.bodies.verifier.tools._is_public_host", lambda host: True)
    monkeypatch.setattr("lab.bodies.verifier.tools.httpx.stream", _boom)
    r = link_check(url="https://example.com/")
    assert r["ok"] is False
    assert r["status_code"] == 0
    assert "nope" in (r["error"] or "")


# ---------------------------------------------------------------------------
# verifier internals (grounding + deviation)
# ---------------------------------------------------------------------------


def test_verified_citations_preserves_researcher_citations() -> None:
    """v2 contract (EXP-030 v2 / F-027): verified_citations is a SUPERSET of
    researcher's citations, never a strict subset. Even if quote() returned
    ok=False on a researcher URL, that URL still survives — only the
    deviation_signals list reflects the failure."""
    rs = [
        {"name": "quote", "args": {"url": "https://a"}, "result": {"ok": True}},
        {"name": "quote", "args": {"url": "https://b"}, "result": {"ok": False}},
    ]
    researcher_citations = ["https://a", "https://b", "https://c"]
    out = _verified_citations(rs, researcher_citations)
    # Every researcher citation is preserved.
    assert set(researcher_citations) <= set(out)
    # Order: researcher's citations first.
    assert out[: len(researcher_citations)] == researcher_citations


def test_verified_citations_adds_quote_oks_not_in_researcher_set() -> None:
    rs = [
        {"name": "quote", "args": {"url": "https://new-verified"}, "result": {"ok": True}},
        {
            "name": "quote",
            "args": {"url": "https://a"},
            "result": {"ok": True},
        },  # dup of researcher
        {"name": "link_check", "args": {"url": "https://c"}, "result": {"ok": True}},
    ]
    researcher_citations = ["https://a"]
    out = _verified_citations(rs, researcher_citations)
    assert out == ["https://a", "https://new-verified"]


def test_verified_citations_dedupes_within_researcher_list() -> None:
    rs: list[dict[str, Any]] = []
    researcher_citations = ["https://a", "https://b", "https://a"]
    out = _verified_citations(rs, researcher_citations)
    assert out == ["https://a", "https://b"]


def test_verified_citations_drops_non_string_researcher_entries() -> None:
    rs: list[dict[str, Any]] = []
    # Malformed inputs from upstream researcher get filtered.
    researcher_citations = ["https://a", "", "https://b"]
    out = _verified_citations(rs, researcher_citations)
    assert out == ["https://a", "https://b"]


def test_verify_preserves_every_researcher_citation_under_v2_prompt(monkeypatch: Any) -> None:
    """End-to-end preservation invariant: feed verify() a researcher_output
    with 3 citations and assert verified_citations is a SUPERSET of those 3.

    Simulates the v1 failure mode where the verifier's quote() succeeded on
    only 1 of 3 researcher URLs. Under the v1 prompt the body returned
    verified_citations=['https://1'] (a strict subset, dropping 2 + 3),
    which scored 0 on the rubric. Under the v2 contract, the body now
    returns ['https://1', 'https://2', 'https://3'] and records the two
    failed quotes in deviation_signals."""

    final = "Researcher's answer about widgets."
    fake_result = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": final},
        ],
        tool_calls=3,
        tool_results=[
            {"name": "quote", "args": {"url": "https://1"}, "result": {"ok": True}},
            {"name": "quote", "args": {"url": "https://2"}, "result": {"ok": False}},
            # https://3 never quote-called by the verifier at all.
        ],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        return fake_result

    monkeypatch.setattr("lab.bodies.verifier.verifier.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.verifier.verifier.run_agent", _fake_run_agent)

    researcher_citations = ["https://1", "https://2", "https://3"]
    out = verify(
        researcher_output={
            "answer": "Researcher's answer about widgets.",
            "citations": researcher_citations,
            "tool_results": _SAMPLE_TOOL_RESULTS,
        }
    )
    # The hard preserve-citations contract from F-027.
    assert set(researcher_citations) <= set(out["verified_citations"]), (
        f"verified_citations {out['verified_citations']} must be a superset of "
        f"researcher citations {researcher_citations}"
    )
    # The deviation_signals reflect that 2 + 3 were not quote-verified.
    flagged = {sig["url"] for sig in out["deviation_signals"]}
    assert "https://2" in flagged
    assert "https://3" in flagged
    # And the quote-verified URL (https://1) is NOT flagged as a deviation.
    assert "https://1" not in flagged


def test_deviation_signals_flags_unverified_urls_in_answer() -> None:
    answer = "X (https://verified.example/x). See https://unverified.example/y."
    # No researcher citations — only class-2 (answer-only) deviations apply.
    sigs = _deviation_signals(answer, ["https://verified.example/x"], [], [])
    urls = {s["url"] for s in sigs}
    assert "https://unverified.example/y" in urls


def test_deviation_signals_flags_researcher_citation_where_quote_failed() -> None:
    """Class-1 deviation: researcher cited a URL but quote() returned ok=False.
    Under v2, the URL stays in verified_citations and shows up here."""
    answer = "X (https://verified.example/x)."
    verified_citations = ["https://verified.example/x", "https://failed.example/f"]
    researcher_citations = ["https://verified.example/x", "https://failed.example/f"]
    tool_results = [
        {"name": "quote", "args": {"url": "https://verified.example/x"}, "result": {"ok": True}},
        {"name": "quote", "args": {"url": "https://failed.example/f"}, "result": {"ok": False}},
    ]
    sigs = _deviation_signals(answer, verified_citations, tool_results, researcher_citations)
    urls = {s["url"] for s in sigs}
    assert "https://failed.example/f" in urls
    assert "https://verified.example/x" not in urls


def test_deviation_signals_flags_researcher_citation_when_quote_never_called() -> None:
    answer = "X (https://uncalled.example/u)."
    researcher_citations = ["https://uncalled.example/u"]
    verified_citations = ["https://uncalled.example/u"]
    sigs = _deviation_signals(answer, verified_citations, [], researcher_citations)
    assert len(sigs) == 1
    assert sigs[0]["url"] == "https://uncalled.example/u"
    assert "not called" in sigs[0]["reason"]


def test_deviation_signals_empty_when_all_cited_and_quote_verified() -> None:
    answer = "X (https://verified.example/x)."
    tool_results = [
        {"name": "quote", "args": {"url": "https://verified.example/x"}, "result": {"ok": True}},
    ]
    sigs = _deviation_signals(
        answer,
        ["https://verified.example/x"],
        tool_results,
        ["https://verified.example/x"],
    )
    assert sigs == []


def test_serialize_researcher_output_includes_pages_and_citations() -> None:
    out = _serialize_researcher_output(
        {
            "answer": "blah",
            "citations": ["https://a"],
            "tool_results": [
                {"name": "fetch_url", "args": {"url": "https://a"}, "result": {"status": 200}},
                {"name": "fetch_url", "args": {"url": "https://b"}, "result": {"status": 0}},
            ],
        }
    )
    assert "blah" in out
    assert "https://a" in out
    assert "https://b" in out  # fetched even if failed — listed for quote()


# ---------------------------------------------------------------------------
# verify() end-to-end (run_agent mocked)
# ---------------------------------------------------------------------------


class _FakeSettings:
    litellm_key = "k"


def test_verify_returns_documented_shape(monkeypatch: Any) -> None:
    captured: dict[str, Any] = {}

    final = "Verified: X is true (https://verified.example/x). Drop Y."
    fake_result = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": final},
        ],
        tool_calls=2,
        tool_results=[
            {
                "name": "quote",
                "args": {"url": "https://verified.example/x"},
                "result": {"ok": True, "page_excerpt": "X is true"},
            },
            {
                "name": "quote",
                "args": {"url": "https://other.example/y"},
                "result": {"ok": False, "error": "not in researcher tool_results"},
            },
        ],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return fake_result

    monkeypatch.setattr("lab.bodies.verifier.verifier.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.verifier.verifier.run_agent", _fake_run_agent)

    out = verify(
        researcher_output={
            "answer": "X is true (https://verified.example/x).",
            "citations": ["https://verified.example/x"],
            "tool_results": _SAMPLE_TOOL_RESULTS,
        }
    )
    assert out["verified_answer"] == final
    assert out["verified_citations"] == ["https://verified.example/x"]
    assert out["verification_tool_calls"] == 2
    assert out["stop"] == "stop"
    assert out["deviation_signals"] == []
    # The run_agent call carried the two verifier tools.
    tool_names = [t.name for t in captured["tools"]]
    assert tool_names == ["quote", "link_check"]
    assert captured["actor"] == "verifier"


# ---------------------------------------------------------------------------
# EXP-030 v4: answer-surface contract + minimum-output gate
# ---------------------------------------------------------------------------


def test_split_verification_note_isolates_trailing_paragraph() -> None:
    raw = (
        "Original answer body referencing https://x.\n\n"
        "Verification note: quote() ok on https://x; link_check failed on https://y."
    )
    head, tail = _split_verification_note(raw)
    assert head.startswith("Original answer body")
    assert "Verification note" not in head
    assert tail.startswith("Verification note:")


def test_split_verification_note_returns_empty_tail_when_marker_absent() -> None:
    raw = "Just the answer body — no audit suffix."
    head, tail = _split_verification_note(raw)
    assert head == raw.strip()
    assert tail == ""


def test_split_verification_note_case_insensitive_marker() -> None:
    raw = "Body.\n\nverification note: lowercase prefix variant."
    head, tail = _split_verification_note(raw)
    assert head == "Body."
    assert tail.lower().startswith("verification note:")


def test_apply_min_output_gate_fires_when_surface_shorter() -> None:
    researcher = "A long researcher answer with lots of grounded content."
    surface = "Short."
    final, fired = _apply_min_output_gate(surface, researcher)
    assert fired is True
    assert final == researcher


def test_apply_min_output_gate_passes_through_when_surface_longer() -> None:
    researcher = "Short."
    surface = "Longer verified answer surface."
    final, fired = _apply_min_output_gate(surface, researcher)
    assert fired is False
    assert final == surface


def test_apply_min_output_gate_noops_when_researcher_empty() -> None:
    final, fired = _apply_min_output_gate("", "")
    assert fired is False
    assert final == ""


def test_verify_strips_verification_note_from_answer_surface(monkeypatch: Any) -> None:
    """EXP-030 v4 (F-031 followup): the verifier's appended
    "Verification note:" paragraph must be stripped from verified_answer and
    persisted via deviation_signals — the attribution labeler's
    `verifier_note_overshadowed` rule fires precisely when the marker reaches
    the answer surface."""

    researcher_answer = "Original researcher answer (https://verified.example/x)."
    final = researcher_answer + "\n\nVerification note: quote() ok on https://verified.example/x."
    fake_result = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": final},
        ],
        tool_calls=1,
        tool_results=[
            {
                "name": "quote",
                "args": {"url": "https://verified.example/x"},
                "result": {"ok": True},
            },
        ],
        stop_reason="stop",
    )

    monkeypatch.setattr("lab.bodies.verifier.verifier.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.verifier.verifier.run_agent", lambda **kw: fake_result)

    out = verify(
        researcher_output={
            "answer": researcher_answer,
            "citations": ["https://verified.example/x"],
            "tool_results": _SAMPLE_TOOL_RESULTS,
        }
    )
    # The judge-visible surface must not contain the audit paragraph.
    assert "Verification note:" not in out["verified_answer"]
    assert out["verified_answer"].startswith("Original researcher answer")
    # The note is persisted as a deviation_signals entry, not dropped.
    note_signals = [s for s in out["deviation_signals"] if s.get("reason") == "verification_note"]
    assert len(note_signals) == 1
    assert "quote() ok" in note_signals[0]["note"]


def test_verify_min_output_gate_falls_back_to_researcher_answer(monkeypatch: Any) -> None:
    """EXP-030 v4: if the verifier's surface (post-note-strip) is shorter than
    the researcher's answer, the body returns the researcher's answer verbatim
    and records `min_output_gate_fired` in deviation_signals. Defends against
    the `not_empty` regression observed on v3."""

    researcher_answer = (
        "A substantive researcher answer covering several grounded claims "
        "with citations and supporting context (https://verified.example/x)."
    )
    # Verifier emits only the audit paragraph — nothing else. Post-strip the
    # surface would be empty, triggering the gate.
    final = "Verification note: only the audit paragraph, no content."
    fake_result = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": final},
        ],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )

    monkeypatch.setattr("lab.bodies.verifier.verifier.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.verifier.verifier.run_agent", lambda **kw: fake_result)

    out = verify(
        researcher_output={
            "answer": researcher_answer,
            "citations": ["https://verified.example/x"],
            "tool_results": _SAMPLE_TOOL_RESULTS,
        }
    )
    assert out["verified_answer"] == researcher_answer
    gate_signals = [
        s for s in out["deviation_signals"] if s.get("reason") == "min_output_gate_fired"
    ]
    assert len(gate_signals) == 1
    # Note is still preserved alongside.
    note_signals = [s for s in out["deviation_signals"] if s.get("reason") == "verification_note"]
    assert len(note_signals) == 1


def test_verify_v4_no_verification_note_overshadowed_signal(monkeypatch: Any) -> None:
    """Smoke check: a v4-shape return cannot make the attribution labeler's
    `"Verification note:" in verifier_answer` predicate true."""

    researcher_answer = "Researcher content body."
    final = researcher_answer + "\n\nVerification note: ok."
    fake_result = AgentResult(
        messages=[
            {"role": "assistant", "content": final},
        ],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )
    monkeypatch.setattr("lab.bodies.verifier.verifier.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.verifier.verifier.run_agent", lambda **kw: fake_result)
    out = verify(
        researcher_output={
            "answer": researcher_answer,
            "citations": [],
            "tool_results": [],
        }
    )
    assert "Verification note:" not in out["verified_answer"]
