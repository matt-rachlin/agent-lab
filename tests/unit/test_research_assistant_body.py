"""Unit tests for `lab.bodies.research_assistant.body` (_draft + _claim_extract).

Pure unit tests: the LLM transport (`lab_completion`) and retrieval
(`_retrieve` / `kb_query`) are monkeypatched. No network, no GPU. The
verifier-grading path IS exercised for real (SymPy runs in-process), so the
end-to-end test confirms a real `_claim_grade` verdict, not a mock.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies.research_assistant import body as ra
from lab.bodies.research_assistant import prompts
from lab.bodies.research_assistant.body import (
    ResearchAnswer,
    ResearchAssistantConfig,
    _build_window,
    _claim_extract,
    _claim_extract_two_stage,
    _coerce_kind,
    _draft,
    _extract_stage1,
    _extract_system_prompt,
    _first_content,
    _format_passages,
    _grade_citation,
    _parse_claims_json,
    _prose_fallback,
    _split_sentences,
    _strip_think,
    research_assistant,
)

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class _FakeSettings:
    litellm_url = "http://localhost:4000"
    litellm_key = "k"


def _resp(content: str) -> dict[str, Any]:
    """Shape a lab_completion-style response dict."""
    return {"choices": [{"message": {"content": content}}]}


def _install(
    monkeypatch: pytest.MonkeyPatch,
    *,
    draft_content: str = "draft answer",
    extract_content: str = "[]",
    hits: list[dict[str, Any]] | None = None,
) -> dict[str, list[Any]]:
    """Wire fake settings + retrieval + lab_completion. The completion fake
    routes by system prompt (draft vs extract). Returns a capture dict."""

    captured: dict[str, list[Any]] = {"messages": [], "kwargs": []}
    monkeypatch.setattr(ra, "get_settings", _FakeSettings)
    monkeypatch.setattr(ra, "_retrieve", lambda *, question, cfg: list(hits or []))

    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        captured["kwargs"].append(kwargs)
        captured["messages"].append(kwargs["messages"])
        sys_prompt = kwargs["messages"][0]["content"]
        if sys_prompt in (
            ra.prompts.EXTRACT_SYSTEM,
            ra.prompts.EXTRACT_SYSTEM_V1,
            ra.prompts.EXTRACT_SYSTEM_V2,
        ):
            return _resp(extract_content)
        return _resp(draft_content)

    monkeypatch.setattr(ra, "lab_completion", _fake_completion)
    return captured


# ---------------------------------------------------------------------------
# think-tag + fence stripping
# ---------------------------------------------------------------------------


def test_strip_think_removes_block() -> None:
    assert _strip_think("<think>reasoning here</think>\nFinal answer.") == "Final answer."


def test_strip_think_removes_orphan_close_tag() -> None:
    # Some Ollama r1 builds emit the close tag with no visible open tag.
    assert _strip_think("hidden reasoning</think>\nThe answer.") == "The answer."


def test_strip_think_noop_without_tags() -> None:
    assert _strip_think("  plain answer  ") == "plain answer"


def test_parse_claims_json_strips_fence_and_think() -> None:
    raw = '<think>picking claims</think>\n```json\n[{"text": "x", "kind": "prose", "payload": {}}]\n```'
    parsed = _parse_claims_json(raw)
    assert parsed == [{"text": "x", "kind": "prose", "payload": {}}]


def test_parse_claims_json_bare_object_becomes_list() -> None:
    assert _parse_claims_json('{"text": "x", "kind": "prose", "payload": {}}') == [
        {"text": "x", "kind": "prose", "payload": {}}
    ]


def test_parse_claims_json_slices_stray_prose_around_array() -> None:
    raw = 'Here are the claims: [{"text": "x", "kind": "prose", "payload": {}}] done.'
    assert _parse_claims_json(raw) == [{"text": "x", "kind": "prose", "payload": {}}]


def test_parse_claims_json_unparseable_returns_empty() -> None:
    assert _parse_claims_json("not json at all, no brackets") == []
    assert _parse_claims_json("[unclosed") == []


def test_first_content_tolerates_malformed() -> None:
    assert _first_content({}) == ""
    assert _first_content(_resp("hi")) == "hi"
    assert _first_content({"choices": [{"message": {"content": None}}]}) == ""


# ---------------------------------------------------------------------------
# _format_passages
# ---------------------------------------------------------------------------


def test_format_passages_empty_returns_sentinel() -> None:
    assert _format_passages([]) == ra.prompts.DRAFT_NO_PASSAGES


def test_format_passages_cites_source_path() -> None:
    hits = [{"source_url": "docs/adr/ADR-042.md", "text": "verifier grounded"}]
    out = _format_passages(hits)
    assert "docs/adr/ADR-042.md" in out
    assert "verifier grounded" in out


# ---------------------------------------------------------------------------
# _coerce_kind
# ---------------------------------------------------------------------------


def test_coerce_kind_known_passthrough() -> None:
    assert _coerce_kind("arithmetic") == "arithmetic"
    assert _coerce_kind("LEAN_THEOREM") == "lean_theorem"


def test_coerce_kind_unknown_to_prose() -> None:
    assert _coerce_kind("wibble") == "prose"
    assert _coerce_kind(None) == "prose"
    assert _coerce_kind(42) == "prose"


def test_prose_fallback_first_sentence() -> None:
    text, kind, payload = _prose_fallback("The first point. The second point.")
    assert kind == "prose"
    assert payload == {}
    assert text == "The first point."


def test_prose_fallback_empty_draft() -> None:
    assert _prose_fallback("   ")[0] == "(empty draft)"


# ---------------------------------------------------------------------------
# _draft
# ---------------------------------------------------------------------------


def test_draft_strips_think_from_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    cap = _install(
        monkeypatch,
        draft_content="<think>let me reason</think>\n2+2 equals 4, see docs/x.md.",
    )
    cfg = ResearchAssistantConfig()
    out = _draft(
        question="what is 2+2?",
        passages=[{"source_url": "docs/x.md", "text": "arithmetic facts"}],
        cfg=cfg,
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    assert out == "2+2 equals 4, see docs/x.md."
    # draft call used the draft timeout + actor.
    kw = cap["kwargs"][0]
    assert kw["timeout_sec"] == cfg.draft_timeout_sec
    assert kw["actor"] == "research_assistant"
    # passage path made it into the user prompt.
    assert "docs/x.md" in kw["messages"][1]["content"]


def test_draft_no_passages_still_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    cap = _install(monkeypatch, draft_content="ungrounded answer")
    out = _draft(
        question="q",
        passages=[],
        cfg=ResearchAssistantConfig(),
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    assert out == "ungrounded answer"
    assert ra.prompts.DRAFT_NO_PASSAGES in cap["kwargs"][0]["messages"][1]["content"]


# ---------------------------------------------------------------------------
# _claim_extract
# ---------------------------------------------------------------------------


def _extract(monkeypatch: pytest.MonkeyPatch, content: str) -> list[Any]:
    monkeypatch.setattr(ra, "lab_completion", lambda **kw: _resp(content))
    return _claim_extract(
        draft="some draft.",
        cfg=ResearchAssistantConfig(),
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )


def test_claim_extract_happy(monkeypatch: pytest.MonkeyPatch) -> None:
    claims = _extract(
        monkeypatch,
        '[{"text": "2+2=4", "kind": "arithmetic", "payload": {"expression": "2 + 2 - (4)"}}]',
    )
    assert claims == [("2+2=4", "arithmetic", {"expression": "2 + 2 - (4)"})]


def test_claim_extract_unparseable_prose_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    claims = _extract(monkeypatch, "the model rambled with no json")
    assert len(claims) == 1
    assert claims[0][1] == "prose"


def test_claim_extract_unknown_kind_coerced(monkeypatch: pytest.MonkeyPatch) -> None:
    claims = _extract(monkeypatch, '[{"text": "c", "kind": "quantum_oracle", "payload": {}}]')
    assert claims == [("c", "prose", {})]


def test_claim_extract_caps_at_15(monkeypatch: pytest.MonkeyPatch) -> None:
    items = ",".join(
        f'{{"text": "claim {i}", "kind": "prose", "payload": {{}}}}' for i in range(40)
    )
    claims = _extract(monkeypatch, f"[{items}]")
    assert len(claims) == ra._MAX_CLAIMS == 15


def test_claim_extract_drops_textless_and_nonobject(monkeypatch: pytest.MonkeyPatch) -> None:
    claims = _extract(
        monkeypatch,
        '[{"text": "", "kind": "prose", "payload": {}}, "junk", '
        '{"text": "keep", "kind": "prose", "payload": {}}]',
    )
    assert claims == [("keep", "prose", {})]


def test_claim_extract_network_error_prose_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(**kw: Any) -> dict[str, Any]:
        raise RuntimeError("proxy down")

    monkeypatch.setattr(ra, "lab_completion", _boom)
    claims = _claim_extract(
        draft="A first sentence. More.",
        cfg=ResearchAssistantConfig(),
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    assert claims == [("A first sentence.", "prose", {})]


# ---------------------------------------------------------------------------
# research_assistant() end-to-end (real _claim_grade via SymPy)
# ---------------------------------------------------------------------------


def test_end_to_end_arithmetic_verified(monkeypatch: pytest.MonkeyPatch) -> None:
    """Draft + extract mocked; grading is REAL — SymPy verifies 2+2=4."""
    _install(
        monkeypatch,
        draft_content="Two plus two is four.",
        extract_content='[{"text": "2+2=4", "kind": "arithmetic", '
        '"payload": {"expression": "2 + 2 - (4)"}}]',
        hits=[{"source_url": "docs/math.md", "text": "arithmetic"}],
    )
    ans = research_assistant(question="what is 2+2?", litellm_key="k")
    assert isinstance(ans, ResearchAnswer)
    assert ans.draft == "Two plus two is four."
    assert len(ans.claims) == 1
    c = ans.claims[0]
    assert c.verifier == "sympy_eval"
    assert c.verdict == "verified"
    assert ans.verified_count == 1
    assert ans.ungraded_claim_rate == 0.0
    assert ans.retrieval_hits[0]["source_url"] == "docs/math.md"


def test_end_to_end_no_retrieval_ablation(monkeypatch: pytest.MonkeyPatch) -> None:
    # Capture the REAL _retrieve before _install patches it, then restore it
    # so we exercise the ablation short-circuit (use_retrieval=False returns
    # [] without ever calling kb_query — no mock needed).
    real_retrieve = ra._retrieve
    cap = _install(
        monkeypatch,
        draft_content="ungrounded.",
        extract_content='[{"text": "p", "kind": "prose", "payload": {}}]',
    )
    monkeypatch.setattr(ra, "_retrieve", real_retrieve)
    cfg = ResearchAssistantConfig(use_retrieval=False)

    ans = research_assistant(question="q", config=cfg, litellm_key="k")
    assert ans.retrieval_hits == []
    # draft prompt saw the no-passages sentinel.
    draft_msgs = cap["messages"][0]
    assert ra.prompts.DRAFT_NO_PASSAGES in draft_msgs[1]["content"]


def test_end_to_end_no_verifier_grounding_ablation(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(
        monkeypatch,
        draft_content="Two plus two is four.",
        extract_content='[{"text": "2+2=4", "kind": "arithmetic", '
        '"payload": {"expression": "2 + 2 - (4)"}}]',
    )
    cfg = ResearchAssistantConfig(use_verifier_grounding=False)
    ans = research_assistant(question="q", config=cfg, litellm_key="k")
    assert len(ans.claims) == 1
    c = ans.claims[0]
    # verifier disabled -> every claim unverified regardless of kind.
    assert c.verifier == "none"
    assert c.verdict == "unverified"
    assert c.evidence == {"reason": "verifier_grounding_disabled"}
    assert ans.ungraded_claim_rate == 1.0


# ---------------------------------------------------------------------------
# Extractor-prompt versioning (EXP-053c)
# ---------------------------------------------------------------------------


def test_config_defaults_to_v2_extractor() -> None:
    assert ResearchAssistantConfig().extractor_prompt_version == "v2"


def test_extract_system_prompt_resolves_versions() -> None:
    assert _extract_system_prompt("v1") is prompts.EXTRACT_SYSTEM_V1
    assert _extract_system_prompt("v2") is prompts.EXTRACT_SYSTEM_V2
    # EXTRACT_SYSTEM aliases the current default (v2).
    assert prompts.EXTRACT_SYSTEM is prompts.EXTRACT_SYSTEM_V2
    # v1 and v2 are genuinely different prompt texts.
    assert prompts.EXTRACT_SYSTEM_V1 != prompts.EXTRACT_SYSTEM_V2
    # Unknown version falls back to v2 (never an empty system prompt).
    assert _extract_system_prompt("bogus") is prompts.EXTRACT_SYSTEM_V2


def _captured_extract_system(monkeypatch: pytest.MonkeyPatch, cfg: ResearchAssistantConfig) -> str:
    """Run _claim_extract with a mocked LLM and return the system prompt
    that was actually sent to lab_completion."""

    seen: dict[str, str] = {}

    def _fake(**kw: Any) -> dict[str, Any]:
        seen["system"] = kw["messages"][0]["content"]
        return _resp("[]")

    monkeypatch.setattr(ra, "lab_completion", _fake)
    _claim_extract(
        draft="some draft.",
        cfg=cfg,
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    return seen["system"]


def test_claim_extract_sends_v2_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = _captured_extract_system(monkeypatch, ResearchAssistantConfig())
    assert sent == prompts.EXTRACT_SYSTEM_V2


def test_claim_extract_sends_v1_when_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = ResearchAssistantConfig(extractor_prompt_version="v1")
    sent = _captured_extract_system(monkeypatch, cfg)
    assert sent == prompts.EXTRACT_SYSTEM_V1


def test_v2_prompt_carries_decision_rules() -> None:
    """The v2 prompt names its five decision rules explicitly."""
    p = prompts.EXTRACT_SYSTEM_V2
    assert "DECISION RULES" in p
    assert "RULE 1 — NUMERIC RELATIONS ARE ARITHMETIC" in p
    assert "RULE 2 — LOGICAL ENTAILMENTS" in p
    assert "RULE 3 — LEAN-PROVABLE MATH STATEMENTS" in p
    assert "RULE 4 — CODE-PROPERTY CLAIMS" in p
    assert "RULE 5" in p
    # Most-load-bearing-first + IN ADDITION-to-citation guidance present.
    assert "MOST LOAD-BEARING FIRST" in p
    assert "IN ADDITION TO" in p


def test_v2_prompt_carries_all_five_payload_examples() -> None:
    """One worked payload example per verifier-backed rule, each matching
    the _grade_* payload contract in body.py."""
    p = prompts.EXTRACT_SYSTEM_V2
    # RULE 1 arithmetic: {"expression": "lhs - (rhs)"} formatted for simplify==0.
    assert '"kind": "arithmetic"' in p
    assert '"expression": "0.840 - 0.800 - (0.040)"' in p
    # RULE 2 logical_entailment: {"smtlib": <NEGATION>} with a check-sat script.
    assert '"kind": "logical_entailment"' in p
    assert '"smtlib":' in p
    assert "(check-sat)" in p
    assert "(assert (not" in p  # the negation is asserted
    # RULE 3 lean_theorem: {"theorem": ..., "proof": ...}.
    assert '"kind": "lean_theorem"' in p
    assert '"theorem": "theorem one_add_one : (1 : Nat) + 1 = 2"' in p
    assert '"proof": ":= by rfl"' in p
    # RULE 4 code_property: hypothesis_check fields.
    assert '"kind": "code_property"' in p
    assert '"function_source":' in p
    assert '"property_body": "assert roundtrip(x) == x"' in p
    assert '"arg_names": "x"' in p
    assert '"strategy_call": "st.integers()"' in p
    # RULE 5 retains citation + prose.
    assert '"citation"' in p
    assert '"prose"' in p


def test_stage1_prompt_excludes_meta_claims() -> None:
    """EXP-053e: stage-1 recall must NOT emit claims about the passages /
    retrieval / answering process (the meta-claim extraction defect that
    structurally inflated FP in the pilot audit)."""
    p = prompts.EXTRACT_STAGE1_SYSTEM
    assert "NEVER emit claims about the passages" in p
    assert "the retrieval, or the answering process itself" in p
    assert "extract only claims about the subject matter" in p
    # The two illustrative meta-claim shapes are named.
    assert "the passages do not mention X" in p
    assert "no information was found about Y" in p


def test_v2_prompt_keeps_output_format_contract() -> None:
    """v2 must keep the JSON-array {text, kind, payload} shape so
    _parse_claims_json is untouched."""
    p = prompts.EXTRACT_SYSTEM_V2
    assert "Return ONLY a JSON array" in p
    assert '"text": <claim sentence, verbatim from the draft>' in p
    assert '"kind": <one' in p
    assert '"payload": <kind-specific object>' in p


# ---------------------------------------------------------------------------
# _grade_citation — retrieval-trust path (ADR-042 / EXP-053 §Rubric)
# ---------------------------------------------------------------------------

_DEFAULT_CFG = ResearchAssistantConfig()
# Pin the mechanical matcher backend for the difflib/token-overlap tests —
# the config default backend is now "minicheck" (would hit the network).
_CITATION_CFG = ResearchAssistantConfig(
    citation_trust_enabled=True, citation_trust_backend="matcher"
)


def test_grade_citation_supported_with_matching_numbers_verified() -> None:
    """Paraphrase match + all claim numbers present -> verified via the
    sequence-window path; evidence carries source_url + scores."""
    claim = "F-034 reports a CI lower bound of 0.72 for the compiled critic."
    passages = [
        {
            "source_url": "docs/findings/F-034.md",
            "text": "In F-034 the compiled critic reports a CI lower bound of 0.72 across seeds.",
        }
    ]
    gc = _grade_citation(claim_text=claim, payload={}, passages=passages, cfg=_CITATION_CFG)
    assert gc.verdict == "verified"
    assert gc.verifier == "retrieval_trust"
    assert gc.evidence["source_url"] == "docs/findings/F-034.md"
    assert gc.evidence["match_path"] == "sequence_window"
    assert gc.evidence["numbers_ok"] is True
    assert gc.evidence["window_ratio"] >= 0.55


def test_grade_citation_number_mismatch_unverified_despite_overlap() -> None:
    """Near-identical wording but a WRONG number -> the number gate blocks
    support on both paths; must NOT grade verified (H2 FP contract)."""
    claim = "F-034 reports a CI lower bound of 0.72 for the compiled critic."
    passages = [
        {
            "source_url": "docs/findings/F-034.md",
            # Same sentence, number changed 0.72 -> 0.55.
            "text": "In F-034 the compiled critic reports a CI lower bound of 0.55 across seeds.",
        }
    ]
    gc = _grade_citation(claim_text=claim, payload={}, passages=passages, cfg=_CITATION_CFG)
    assert gc.verdict == "unverified"
    assert gc.verifier == "retrieval_trust"
    assert gc.evidence["reason"] == "no_supporting_passage"
    # The text was a strong paraphrase match, so best_score is high even
    # though the number gate withheld support.
    assert gc.evidence["best_score"] >= 0.55


def test_grade_citation_token_overlap_no_numbers_verified() -> None:
    """No numbers in claim; a long passage dilutes the window ratio below
    threshold, but >=0.7 of content tokens appear -> token_overlap path."""
    claim = "verifier grounds deployable local agents"
    passages = [
        {
            "source_url": "docs/adr/ADR-042.md",
            "text": (
                "the verifier subsystem in our overall stack reliably grounds every "
                "deployable local agents pipeline across the entire distributed lab "
                "evaluation environment as documented at length elsewhere today"
            ),
        }
    ]
    gc = _grade_citation(claim_text=claim, payload={}, passages=passages, cfg=_CITATION_CFG)
    assert gc.verdict == "verified"
    assert gc.evidence["match_path"] == "token_overlap"
    assert gc.evidence["token_overlap"] >= 0.7
    assert gc.evidence["window_ratio"] < 0.55


def test_grade_citation_no_passages_unverified() -> None:
    """arm-no-retrieval: no passages to check -> unverified, best_score 0."""
    gc = _grade_citation(claim_text="anything at all", payload={}, passages=[], cfg=_CITATION_CFG)
    assert gc.verdict == "unverified"
    assert gc.verifier == "retrieval_trust"
    assert gc.evidence == {"reason": "no_supporting_passage", "best_score": 0.0}


def test_grade_citation_unrelated_passage_unverified() -> None:
    """A passage with neither a paraphrase match nor token overlap does not
    support the claim."""
    claim = "The compiled critic reports a CI lower bound of 0.72."
    passages = [{"source_url": "docs/other.md", "text": "Bananas ripen best at room temperature."}]
    gc = _grade_citation(claim_text=claim, payload={}, passages=passages, cfg=_CITATION_CFG)
    assert gc.verdict == "unverified"
    assert gc.evidence["reason"] == "no_supporting_passage"


def test_grade_citation_knob_off_restores_stub() -> None:
    """citation_trust_enabled=False -> the Phase-1 stub (verifier none)."""
    claim = "F-034 reports a CI lower bound of 0.72 for the compiled critic."
    passages = [
        {
            "source_url": "docs/findings/F-034.md",
            "text": "In F-034 the compiled critic reports a CI lower bound of 0.72 across seeds.",
        }
    ]
    cfg = ResearchAssistantConfig(citation_trust_enabled=False)
    gc = _grade_citation(claim_text=claim, payload={}, passages=passages, cfg=cfg)
    assert gc.verdict == "unverified"
    assert gc.verifier == "none"
    assert gc.evidence == {"reason": "citation_retrieval_trust_not_yet_wired"}


def test_grade_citation_picks_strongest_supporting_passage() -> None:
    """Among multiple supporting passages, evidence names the strongest
    sentence-window match."""
    claim = "The verifier grounds deployable local agents in the lab."
    passages = [
        {"source_url": "weak.md", "text": "verifier grounds deployable local agents somewhere"},
        {
            "source_url": "strong.md",
            "text": "The verifier grounds deployable local agents in the lab.",
        },
    ]
    gc = _grade_citation(claim_text=claim, payload={}, passages=passages, cfg=_CITATION_CFG)
    assert gc.verdict == "verified"
    assert gc.evidence["source_url"] == "strong.md"


def test_end_to_end_citation_verified(monkeypatch: pytest.MonkeyPatch) -> None:
    """research_assistant() threads retrieval hits into citation grading."""
    _install(
        monkeypatch,
        draft_content="F-034 reports a CI lower bound of 0.72.",
        extract_content='[{"text": "F-034 reports a CI lower bound of 0.72.", '
        '"kind": "citation", "payload": {}}]',
        hits=[
            {
                "source_url": "docs/findings/F-034.md",
                "text": "F-034 reports a CI lower bound of 0.72 for the compiled critic.",
            }
        ],
    )
    ans = research_assistant(
        question="what CI does F-034 report?",
        config=_CITATION_CFG,
        litellm_key="k",
    )
    assert len(ans.claims) == 1
    c = ans.claims[0]
    assert c.verifier == "retrieval_trust"
    assert c.verdict == "verified"
    assert ans.verified_count == 1


def test_end_to_end_citation_no_verifier_grounding_short_circuits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """use_verifier_grounding=False short-circuits before the citation path,
    even with a matching passage present."""
    _install(
        monkeypatch,
        draft_content="F-034 reports a CI lower bound of 0.72.",
        extract_content='[{"text": "F-034 reports a CI lower bound of 0.72.", '
        '"kind": "citation", "payload": {}}]',
        hits=[
            {
                "source_url": "docs/findings/F-034.md",
                "text": "F-034 reports a CI lower bound of 0.72 for the compiled critic.",
            }
        ],
    )
    cfg = ResearchAssistantConfig(use_verifier_grounding=False)
    ans = research_assistant(question="q", config=cfg, litellm_key="k")
    c = ans.claims[0]
    assert c.verifier == "none"
    assert c.verdict == "unverified"
    assert c.evidence == {"reason": "verifier_grounding_disabled"}


# ---------------------------------------------------------------------------
# v3 sentence splitter (_split_sentences)
# ---------------------------------------------------------------------------


def test_split_sentences_blank_returns_empty() -> None:
    assert _split_sentences("") == []
    assert _split_sentences("   \n  ") == []


def test_split_sentences_basic_two() -> None:
    out = _split_sentences("The first sentence is here now. The second sentence is here too.")
    assert out == [
        "The first sentence is here now.",
        "The second sentence is here too.",
    ]


def test_split_sentences_merges_short_leading_fragment() -> None:
    # "e.g." is shorter than the min length, so it folds forward into the
    # following clause instead of becoming its own focus window.
    out = _split_sentences("e.g. This is a genuine standalone sentence.")
    assert out == ["e.g. This is a genuine standalone sentence."]


def test_split_sentences_merges_trailing_short_fragment() -> None:
    out = _split_sentences("This is a full-length sentence here. OK.")
    assert out == ["This is a full-length sentence here. OK."]


def test_split_sentences_splits_on_newlines() -> None:
    out = _split_sentences("First line content here now.\nSecond line content here now.")
    assert out == [
        "First line content here now.",
        "Second line content here now.",
    ]


def test_split_sentences_handles_question_and_bang() -> None:
    # All three sentences are >= the merge threshold, so none fold together.
    out = _split_sentences(
        "Is the KB sealed right now? Yes it is certainly sealed! The sweep is done here."
    )
    assert out == [
        "Is the KB sealed right now?",
        "Yes it is certainly sealed!",
        "The sweep is done here.",
    ]


# ---------------------------------------------------------------------------
# v3 window construction (_build_window)
# ---------------------------------------------------------------------------

_WINDOW_SENTENCES = [
    "Sentence zero is here.",
    "Sentence one is here.",
    "Sentence two is here.",
    "Sentence three is the focus.",
    "Sentence four follows here.",
    "Sentence five is unused.",
]


def test_build_window_mid_document() -> None:
    w = _build_window(question="What happened?", sentences=_WINDOW_SENTENCES, focus_idx=3)
    assert "Question: What happened?" in w
    assert "FOCUS SENTENCE" in w
    assert "Sentence three is the focus." in w
    # Up to 3 preceding sentences carried (0,1,2), exactly 1 following (4).
    assert "Sentence zero is here." in w
    assert "Sentence one is here." in w
    assert "Sentence two is here." in w
    assert "Sentence four follows here." in w
    # 4th-back and 2nd-forward are NOT in the window.
    assert "Sentence five is unused." not in w
    # Focus line appears exactly once (context sections don't repeat it).
    assert w.count("Sentence three is the focus.") == 1


def test_build_window_first_sentence_has_no_preceding() -> None:
    w = _build_window(question="Q?", sentences=_WINDOW_SENTENCES, focus_idx=0)
    assert "Context (preceding sentences):" not in w
    assert "Sentence zero is here." in w
    # One following sentence still carried.
    assert "Sentence one is here." in w


def test_build_window_last_sentence_has_no_following() -> None:
    w = _build_window(question="Q?", sentences=_WINDOW_SENTENCES, focus_idx=5)
    assert "Context (following sentence):" not in w
    assert "Sentence five is unused." in w


# ---------------------------------------------------------------------------
# v3 two-stage extraction flow (mocked LLM: stage1 -> strings, stage2 -> typed)
# ---------------------------------------------------------------------------


def _focus_line(window: str) -> str:
    """The line immediately after the FOCUS marker in a rendered window."""
    lines = window.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith(">>> FOCUS SENTENCE"):
            return lines[i + 1]
    return ""


def _install_v3_llm(
    monkeypatch: pytest.MonkeyPatch,
    *,
    stage2_content: str,
    stage1_by_focus: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Route stage-1 (per-window) vs stage-2 (typing) LLM calls.

    Stage 1 echoes the focus sentence as a single claim string unless a
    per-focus override is supplied; stage 2 returns ``stage2_content``. The
    returned dict counts calls + records the stage-1 windows seen.
    """
    stage1_by_focus = stage1_by_focus or {}
    counts: dict[str, Any] = {"stage1": 0, "stage2": 0, "windows": []}

    def _fake(**kw: Any) -> dict[str, Any]:
        sysp = kw["messages"][0]["content"]
        if sysp == prompts.EXTRACT_STAGE1_SYSTEM:
            counts["stage1"] += 1
            window = kw["messages"][1]["content"]
            counts["windows"].append(window)
            focus = _focus_line(window)
            if focus in stage1_by_focus:
                return _resp(stage1_by_focus[focus])
            import json as _json

            return _resp(_json.dumps([focus]))
        if sysp == prompts.EXTRACT_STAGE2_SYSTEM:
            counts["stage2"] += 1
            return _resp(stage2_content)
        return _resp("draft answer")

    monkeypatch.setattr(ra, "lab_completion", _fake)
    return counts


def test_v3_two_stage_flow_types_stage1_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    draft = "The gain is 0.040 over the baseline value. F-038 reports a pass rate."
    counts = _install_v3_llm(
        monkeypatch,
        stage2_content=(
            '[{"text": "The gain is 0.040 over the baseline value.", "kind": '
            '"arithmetic", "payload": {"expression": "0.840 - 0.800 - (0.040)"}}, '
            '{"text": "F-038 reports a pass rate.", "kind": "citation", "payload": {}}]'
        ),
    )
    cfg = ResearchAssistantConfig(extractor_prompt_version="v3")
    claims = _claim_extract_two_stage(
        draft=draft,
        question="What is the gain?",
        cfg=cfg,
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    # One stage-1 call per sentence (2), exactly one stage-2 typing call.
    assert counts["stage1"] == 2
    assert counts["stage2"] == 1
    # Stage-1 windows carried the question.
    assert all("Question: What is the gain?" in w for w in counts["windows"])
    # Stage-2 typing produced the typed claims.
    assert claims == [
        (
            "The gain is 0.040 over the baseline value.",
            "arithmetic",
            {"expression": "0.840 - 0.800 - (0.040)"},
        ),
        ("F-038 reports a pass rate.", "citation", {}),
    ]


def test_v3_dispatch_via_claim_extract(monkeypatch: pytest.MonkeyPatch) -> None:
    """_claim_extract routes to the two-stage path when version is v3."""
    counts = _install_v3_llm(
        monkeypatch,
        stage2_content='[{"text": "A checkable claim here now.", "kind": "prose", "payload": {}}]',
    )
    cfg = ResearchAssistantConfig(extractor_prompt_version="v3")
    claims = _claim_extract(
        draft="A checkable claim here now.",
        question="q",
        cfg=cfg,
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    assert counts["stage1"] == 1
    assert counts["stage2"] == 1
    assert claims == [("A checkable claim here now.", "prose", {})]


def test_v3_stage1_empty_falls_back_to_prose(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every window returns [] -> no stage-1 claims -> prose fallback, and
    stage 2 is never called."""
    counts = _install_v3_llm(
        monkeypatch,
        stage2_content="[]",
        stage1_by_focus={},
    )

    # Force stage-1 to return [] for every focus by overriding the fake.
    def _empty_stage1(**kw: Any) -> dict[str, Any]:
        sysp = kw["messages"][0]["content"]
        if sysp == prompts.EXTRACT_STAGE1_SYSTEM:
            counts["stage1"] += 1
            return _resp("[]")
        if sysp == prompts.EXTRACT_STAGE2_SYSTEM:
            counts["stage2"] += 1
            return _resp("[]")
        return _resp("draft")

    monkeypatch.setattr(ra, "lab_completion", _empty_stage1)
    cfg = ResearchAssistantConfig(extractor_prompt_version="v3")
    claims = _claim_extract_two_stage(
        draft="First sentence here now. Second sentence here now.",
        question="q",
        cfg=cfg,
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    assert counts["stage2"] == 0  # never reached
    assert len(claims) == 1
    assert claims[0][1] == "prose"


def test_v3_stage2_empty_falls_back_to_prose(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stage 1 yields claims but stage 2 returns nothing typeable -> prose."""
    _install_v3_llm(monkeypatch, stage2_content="not json at all")
    cfg = ResearchAssistantConfig(extractor_prompt_version="v3")
    claims = _claim_extract_two_stage(
        draft="A first real sentence here. A second real sentence here.",
        question="q",
        cfg=cfg,
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    assert len(claims) == 1
    assert claims[0][1] == "prose"


def test_v3_stage1_dedups_and_skips_failed_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Duplicate stage-1 strings collapse; a per-window transport error drops
    only that window, not the stage."""
    call = {"n": 0}

    def _fake(**kw: Any) -> dict[str, Any]:
        sysp = kw["messages"][0]["content"]
        if sysp != prompts.EXTRACT_STAGE1_SYSTEM:
            return _resp("draft")
        call["n"] += 1
        if call["n"] == 2:
            raise RuntimeError("window 2 transport blip")
        # Every surviving window emits the SAME claim -> dedup to one.
        return _resp('["the one shared claim"]')

    monkeypatch.setattr(ra, "lab_completion", _fake)
    cfg = ResearchAssistantConfig(extractor_prompt_version="v3")
    strings = _extract_stage1(
        draft="Sentence one is here now. Sentence two is here now. Sentence three is here now.",
        question="q",
        cfg=cfg,
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    # 3 windows attempted, window 2 raised, windows 1 & 3 returned the same
    # string -> deduped to a single claim.
    assert call["n"] == 3
    assert strings == ["the one shared claim"]


def test_v3_stage1_ignores_non_string_items(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stage 1 output is strings; any object items are dropped defensively."""

    def _fake(**kw: Any) -> dict[str, Any]:
        sysp = kw["messages"][0]["content"]
        if sysp != prompts.EXTRACT_STAGE1_SYSTEM:
            return _resp("draft")
        return _resp('["keep me", {"text": "drop me"}, 42, "  "]')

    monkeypatch.setattr(ra, "lab_completion", _fake)
    cfg = ResearchAssistantConfig(extractor_prompt_version="v3")
    strings = _extract_stage1(
        draft="Only one real sentence lives here now.",
        question="q",
        cfg=cfg,
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    assert strings == ["keep me"]


def test_v2_single_call_path_unaffected_by_v3(monkeypatch: pytest.MonkeyPatch) -> None:
    """The v2 default path stays single-call: exactly one completion, and it
    carries the v2 system prompt (never a stage-1/stage-2 prompt)."""
    seen: list[str] = []

    def _fake(**kw: Any) -> dict[str, Any]:
        seen.append(kw["messages"][0]["content"])
        return _resp('[{"text": "c", "kind": "prose", "payload": {}}]')

    monkeypatch.setattr(ra, "lab_completion", _fake)
    claims = _claim_extract(
        draft="A sentence. Another sentence.",
        question="q",
        cfg=ResearchAssistantConfig(),  # default v2
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="k",
    )
    assert len(seen) == 1
    assert seen[0] == prompts.EXTRACT_SYSTEM_V2
    assert claims == [("c", "prose", {})]


# ---------------------------------------------------------------------------
# MiniCheck citation backend (mocked httpx)
# ---------------------------------------------------------------------------

_MINICHECK_CFG = ResearchAssistantConfig(
    citation_trust_enabled=True, citation_trust_backend="minicheck"
)


class _FakeResp:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


def test_config_default_citation_backend_is_minicheck() -> None:
    cfg = ResearchAssistantConfig()
    assert cfg.citation_trust_backend == "minicheck"
    # Master switch still defaults OFF (pre-reg flips it at dispatch).
    assert cfg.citation_trust_enabled is False
    assert cfg.minicheck_url.startswith("http")


def test_grade_citation_minicheck_supported_verified(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def _fake_post(url: str, **kw: Any) -> _FakeResp:
        captured["url"] = url
        captured["json"] = kw.get("json")
        captured["timeout"] = kw.get("timeout")
        return _FakeResp({"supported": True, "max_prob": 0.93, "tau": 0.5})

    monkeypatch.setattr(ra.httpx, "post", _fake_post)
    passages = [{"source_url": "docs/x.md", "text": "grounding passage text"}]
    gc = _grade_citation(claim_text="the claim", payload={}, passages=passages, cfg=_MINICHECK_CFG)
    assert gc.verdict == "verified"
    assert gc.verifier == "retrieval_trust"
    assert gc.evidence == {"backend": "minicheck", "max_prob": 0.93, "tau": 0.5}
    # POST shape: /check route, {claim, passages}, 20s timeout.
    assert captured["url"].endswith("/check")
    assert captured["json"] == {"claim": "the claim", "passages": ["grounding passage text"]}
    assert captured["timeout"] == 20.0


def test_grade_citation_minicheck_below_tau_unverified(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ra.httpx,
        "post",
        lambda url, **kw: _FakeResp({"supported": False, "max_prob": 0.21, "tau": 0.5}),
    )
    gc = _grade_citation(
        claim_text="the claim",
        payload={},
        passages=[{"source_url": "docs/x.md", "text": "unrelated passage"}],
        cfg=_MINICHECK_CFG,
    )
    assert gc.verdict == "unverified"
    assert gc.verifier == "retrieval_trust"
    assert gc.evidence == {"backend": "minicheck", "reason": "below_tau", "max_prob": 0.21}


def test_grade_citation_minicheck_unavailable_soft_degrades(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _boom(url: str, **kw: Any) -> _FakeResp:
        raise ra.httpx.ConnectError("connection refused")

    monkeypatch.setattr(ra.httpx, "post", _boom)
    gc = _grade_citation(
        claim_text="the claim",
        payload={},
        passages=[{"source_url": "docs/x.md", "text": "passage"}],
        cfg=_MINICHECK_CFG,
    )
    # Soft-degrade: never raises, verdict unverified with the unavailable marker.
    assert gc.verdict == "unverified"
    assert gc.verifier == "retrieval_trust"
    assert gc.evidence == {"backend": "minicheck", "reason": "minicheck_unavailable"}


def test_grade_citation_minicheck_disabled_returns_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    """citation_trust_enabled=False short-circuits before any HTTP call."""

    def _should_not_call(url: str, **kw: Any) -> _FakeResp:
        raise AssertionError("minicheck must not be called when trust disabled")

    monkeypatch.setattr(ra.httpx, "post", _should_not_call)
    cfg = ResearchAssistantConfig(citation_trust_backend="minicheck")  # enabled=False
    gc = _grade_citation(
        claim_text="c",
        payload={},
        passages=[{"source_url": "docs/x.md", "text": "t"}],
        cfg=cfg,
    )
    assert gc.verifier == "none"
    assert gc.evidence == {"reason": "citation_retrieval_trust_not_yet_wired"}


def test_end_to_end_citation_minicheck_verified(monkeypatch: pytest.MonkeyPatch) -> None:
    """research_assistant() routes a citation claim through the minicheck
    backend when configured."""
    _install(
        monkeypatch,
        draft_content="F-034 reports a CI lower bound of 0.72.",
        extract_content='[{"text": "F-034 reports a CI lower bound of 0.72.", '
        '"kind": "citation", "payload": {}}]',
        hits=[{"source_url": "docs/findings/F-034.md", "text": "F-034 CI lower bound 0.72"}],
    )
    monkeypatch.setattr(
        ra.httpx,
        "post",
        lambda url, **kw: _FakeResp({"supported": True, "max_prob": 0.88, "tau": 0.5}),
    )
    ans = research_assistant(question="q", config=_MINICHECK_CFG, litellm_key="k")
    assert len(ans.claims) == 1
    c = ans.claims[0]
    assert c.verifier == "retrieval_trust"
    assert c.verdict == "verified"
    assert c.evidence["backend"] == "minicheck"
    assert ans.verified_count == 1


# ---------------------------------------------------------------------------
# Bespoke-MiniCheck-7B citation backend (EXP-053f; mocked httpx)
# ---------------------------------------------------------------------------

_BESPOKE_CFG = ResearchAssistantConfig(
    citation_trust_enabled=True, citation_trust_backend="bespoke"
)


def test_config_backend_literal_accepts_bespoke() -> None:
    cfg = ResearchAssistantConfig(citation_trust_backend="bespoke")
    assert cfg.citation_trust_backend == "bespoke"


def test_grade_citation_bespoke_sends_backend_field_and_verifies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def _fake_post(url: str, **kw: Any) -> _FakeResp:
        captured["url"] = url
        captured["json"] = kw.get("json")
        captured["timeout"] = kw.get("timeout")
        # Bespoke server returns tau=None (threshold-free yes/no).
        return _FakeResp({"supported": True, "max_prob": 1.0, "tau": None, "backend": "bespoke"})

    monkeypatch.setattr(ra.httpx, "post", _fake_post)
    passages = [{"source_url": "docs/x.md", "text": "grounding passage text"}]
    gc = _grade_citation(claim_text="the claim", payload={}, passages=passages, cfg=_BESPOKE_CFG)
    assert gc.verdict == "verified"
    assert gc.verifier == "retrieval_trust"
    # Evidence echoes the bespoke backend + the (null) tau.
    assert gc.evidence == {"backend": "bespoke", "max_prob": 1.0, "tau": None}
    # The POST body carries backend="bespoke" (minicheck omits it).
    assert captured["json"] == {
        "claim": "the claim",
        "passages": ["grounding passage text"],
        "backend": "bespoke",
    }
    assert captured["url"].endswith("/check")
    assert captured["timeout"] == 20.0


def test_grade_citation_minicheck_omits_backend_field(monkeypatch: pytest.MonkeyPatch) -> None:
    """The minicheck (default ft5) path must NOT send a backend field — the
    server default is ft5, preserving prior semantics."""
    captured: dict[str, Any] = {}

    def _fake_post(url: str, **kw: Any) -> _FakeResp:
        captured["json"] = kw.get("json")
        return _FakeResp({"supported": False, "max_prob": 0.1, "tau": 0.95})

    monkeypatch.setattr(ra.httpx, "post", _fake_post)
    _grade_citation(
        claim_text="c",
        payload={},
        passages=[{"source_url": "d.md", "text": "t"}],
        cfg=_MINICHECK_CFG,
    )
    assert "backend" not in captured["json"]


def test_grade_citation_bespoke_below_tau_unverified(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ra.httpx,
        "post",
        lambda url, **kw: _FakeResp(
            {"supported": False, "max_prob": 0.0, "tau": None, "backend": "bespoke"}
        ),
    )
    gc = _grade_citation(
        claim_text="the claim",
        payload={},
        passages=[{"source_url": "docs/x.md", "text": "unrelated passage"}],
        cfg=_BESPOKE_CFG,
    )
    assert gc.verdict == "unverified"
    assert gc.evidence == {"backend": "bespoke", "reason": "below_tau", "max_prob": 0.0}


def test_grade_citation_bespoke_502_soft_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    """The service returns 502 on an ollama/bespoke fault -> raise_for_status
    raises HTTPStatusError -> body soft-degrades to unverified, NEVER raises."""

    class _Err502:
        def raise_for_status(self) -> None:
            raise ra.httpx.HTTPStatusError(
                "502",
                request=None,
                response=None,  # type: ignore[arg-type]
            )

        def json(self) -> dict[str, Any]:  # pragma: no cover - never reached
            return {}

    monkeypatch.setattr(ra.httpx, "post", lambda url, **kw: _Err502())
    gc = _grade_citation(
        claim_text="the claim",
        payload={},
        passages=[{"source_url": "docs/x.md", "text": "passage"}],
        cfg=_BESPOKE_CFG,
    )
    assert gc.verdict == "unverified"
    assert gc.verifier == "retrieval_trust"
    assert gc.evidence == {"backend": "bespoke", "reason": "minicheck_unavailable"}
