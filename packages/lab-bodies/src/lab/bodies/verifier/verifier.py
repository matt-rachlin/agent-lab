"""Verifier body (EXP-018, ADR-014 Stage 2): a constrained read-only LAR
caller that audits a researcher's grounded `{answer, citations, tool_results}`
payload against the sources the researcher actually fetched.

Mirrors the synthesizer's thin-caller pattern (`lab.bodies.synthesizer`): it
supplies a system prompt, a tool list, and a return shape, and delegates the
bounded tool-use loop, audit, and side-effect gate to
`lab.platform.agent_runtime.run_agent`.

The verifier has TWO tools and no others:

- `quote(url, substring)` — read-only check that `substring` appears in the
  researcher's already-fetched page for `url`. Cannot do new searches. Bound
  to the researcher's `tool_results` via the closure factory in
  `lab.bodies.verifier.tools.verification_tools`.
- `link_check(url)` — `external_read` URL-liveness check. Cannot read content.

Together they enforce the EXP-018 design contract: the verifier confirms or
rejects the researcher's claims using only what the researcher already
retrieved. Any failure attributable to the verifier is therefore genuinely a
verification failure, not "the verifier decided to redo the research" — that
sharpness is what makes the EXP-018 H4 attribution gate well-posed.

Preserve-citations contract (EXP-030 v2 / F-027, 2026-06-17): the verifier
is "flag, don't strip". `verified_citations` is the UNION of researcher's
citations and any new URLs quote-verified at audit time, never a strict
subset that drops a researcher citation. Failed quote() calls and answer-only
URLs flow into `deviation_signals` for the rubric judge to weigh; deletion
is a body-level forbidden operation, enforced post-hoc in
`_verified_citations` rather than left to the model's prompt-following.

Answer-surface contract (EXP-030 v4 / F-031, 2026-06-18): the verifier's
appended "Verification note:" paragraph is body-stripped from the
`verified_answer` returned to downstream judges and persisted in
`deviation_signals` (reason `verification_note`) instead. This addresses
the `verifier_note_overshadowed` failure mode (40.7% of v3 pipeline failures
per attribution labeler v2) where the trailing note pushed the original
answer out of the visible/scored region. The inline `[unverified]` URL
annotations are RETAINED — they decorate URLs in place, not as a trailing
paragraph. A minimum-output gate enforces that the verifier never returns
an answer shorter than the researcher's; if it would, the body returns the
researcher's answer verbatim and records `min_output_gate_fired` in
`deviation_signals`.

Returns:
    {
        verified_answer: str,            # verifier's final assistant message
        verified_citations: list[str],   # superset of researcher.citations
        deviation_signals: list[dict],   # researcher URLs where quote() failed
                                         # / wasn't called, plus URLs named in
                                         # verified_answer that were neither
                                         # cited nor quote-verified — H2 signal
        verification_tool_calls: int,    # number of tool calls the verifier made
        stop: str,                       # run_agent stop reason
    }
"""

from __future__ import annotations

import re
from typing import Any

from lab.bodies.verifier.tools import verification_tools
from lab.core.settings import get_settings
from lab.platform.agent_runtime import run_agent

_SYSTEM = """You are the lab's research verifier. You CANNOT do new web searches \
or fetch new pages — you only verify what the researcher already retrieved.

Your job is to FLAG, not STRIP. You are graded on the QUALITY of your \
deviation_signals, NOT on how much text you removed from the researcher's \
answer. Removing a researcher's citation or rewriting their answer to drop \
content is a verification failure on your part, not a success.

Your tools:
- quote(url, substring): confirm a literal substring appears in the researcher's \
already-fetched page for `url`. Read-only.
- link_check(url): re-validate that a URL still resolves. Liveness only — no content.

Hard rules — DO NOT violate these:
- You MUST preserve every citation the researcher returned. You are NOT \
authorized to delete a researcher's citation. If quote() returns ok=False for \
one of the researcher's URLs, the URL still stays in the answer and the \
citation still stands; you record it in deviation_signals with reason \
"quote returned ok=False" and move on.
- You MUST preserve the researcher's answer text body. Your only authorized \
edits are: (a) appending a single "Verification note:" paragraph at the very \
end summarizing what verified / what did not, and (b) annotating individual \
unverified URLs inline with the suffix "[unverified]" (do not delete the URL).
- If you find yourself writing a "corrected" or "trimmed" version of the \
answer, stop — that is over-correction. Re-emit the researcher's answer \
verbatim, then append your Verification note.

Method:
1. Read the researcher's answer and grounded citations.
2. For each citation, call quote() with a substring from the answer that the \
citation is meant to support. If quote() returns ok=False, the citation \
remains; record it in your Verification note as unverified by quote().
3. If the answer names URLs the researcher did NOT cite, call link_check() \
on them. Annotate them "[unverified]" inline if link_check returns ok=False, \
but do not delete them.
4. Produce the FINAL ANSWER as: (i) the researcher's answer text reproduced \
exactly, with at most "[unverified]" suffixes appended to individual URLs, \
followed by (ii) a "Verification note:" paragraph listing which citations \
quote()-verified and which did not.

Be terse and accurate in the Verification note. When you have audited the \
citations, write the final answer as a plain assistant message with no further \
tool calls."""

#: URLs the verifier's answer mentions. Conservative — matches the obvious
#: ``http(s)://...`` token shape, stops at whitespace or closing punctuation.
_URL_RE = re.compile(r"https?://[^\s)\]\"'<>]+")

#: Trailing prose punctuation stripped from each matched URL ("see https://x,"
#: should yield "https://x").
_TRAILING_PUNCT = ".,;:!?)"

#: Marker the v3 _SYSTEM prompt instructs the verifier to emit before its
#: trailing audit paragraph. EXP-030 v4 strips this paragraph from the
#: answer surface (it stays in deviation_signals) to defeat the
#: `verifier_note_overshadowed` failure mode.
_VERIFICATION_NOTE_MARKER = "Verification note:"


def _split_verification_note(verified_answer: str) -> tuple[str, str]:
    """Split the verifier's final answer into ``(answer_surface, note_text)``.

    The v3 prompt licenses the verifier to append a single "Verification note:"
    paragraph at the end. Under v4 we surface only the pre-note body to the
    judge and persist the note via `deviation_signals` so the audit content is
    not lost. The split is conservative: case-insensitive search for the
    marker at the start of a line; if the marker is absent the answer is
    returned unchanged. Surrounding whitespace is trimmed from both halves.
    """
    if not verified_answer:
        return "", ""
    # Match the marker at the start of any line (allow optional leading
    # whitespace), case-insensitive — some models emit "verification note:".
    pattern = re.compile(r"(?im)^\s*" + re.escape(_VERIFICATION_NOTE_MARKER))
    match = pattern.search(verified_answer)
    if match is None:
        return verified_answer.strip(), ""
    head = verified_answer[: match.start()].rstrip()
    tail = verified_answer[match.start() :].strip()
    return head, tail


def _apply_min_output_gate(
    verifier_answer_surface: str,
    researcher_answer: str,
) -> tuple[str, bool]:
    """Enforce: verifier MUST NOT return an answer shorter than the
    researcher's. Returns ``(answer, gate_fired)``.

    Length is measured in characters of the trimmed strings — cheap, robust,
    and aligned with how the judge consumes the surface. When the gate fires,
    the researcher's answer is returned verbatim and the body records the
    event in `deviation_signals` (reason `min_output_gate_fired`) so analysis
    can quantify how often the verifier would have under-emitted post-strip.
    """
    researcher = (researcher_answer or "").strip()
    surface = (verifier_answer_surface or "").strip()
    if researcher and len(surface) < len(researcher):
        return researcher, True
    return surface, False


def _final_answer(messages: list[dict[str, Any]]) -> str:
    """The last assistant message with text content and no tool calls = the
    verifier's verdict. Falls back to the last assistant message with any
    content if no terminal message was produced (e.g., max_turns hit)."""
    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    for msg in reversed(messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def _quote_verified_urls(verifier_tool_results: list[dict[str, Any]]) -> list[str]:
    """URLs the verifier explicitly quote-verified (ok=True) in this run.

    Order-preserving, deduped. Internal helper — the public verified_citations
    is the UNION of these and the researcher's citations under the
    "flag, don't strip" contract (EXP-030 v2 prompt amendment, F-027).
    """
    seen: set[str] = set()
    out: list[str] = []
    for r in verifier_tool_results:
        if r.get("name") != "quote":
            continue
        result = r.get("result")
        if not isinstance(result, dict) or result.get("ok") is not True:
            continue
        url = (r.get("args") or {}).get("url")
        if not isinstance(url, str) or not url or url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out


def _verified_citations(
    verifier_tool_results: list[dict[str, Any]],
    researcher_citations: list[str],
) -> list[str]:
    """Preserve-citations contract (EXP-030 v2 / F-027): verified_citations is
    the UNION of researcher's citations and any new URLs the verifier
    quote-verified — never a strict subset that drops a researcher citation.

    Order: researcher's citations first (in their original order, deduped),
    then any quote-verified URLs the researcher did not list. This makes the
    contract `set(researcher_citations) <= set(verified_citations)` an
    invariant of the body, independent of how the model behaves at runtime.

    Per the v2 prompt edit, the verifier is graded on `deviation_signals`
    quality — recording WHICH researcher URLs failed quote() — not on
    deletion. Deletion is now a body-level forbidden operation.
    """
    seen: set[str] = set()
    out: list[str] = []
    for url in researcher_citations:
        if isinstance(url, str) and url and url not in seen:
            seen.add(url)
            out.append(url)
    for url in _quote_verified_urls(verifier_tool_results):
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def _deviation_signals(
    verified_answer: str,
    verified_citations: list[str],
    verifier_tool_results: list[dict[str, Any]],
    researcher_citations: list[str],
) -> list[dict[str, str]]:
    """The verifier's flag set (EXP-030 v2 / F-027 prompt edit).

    Two classes of signal — both are flags, never grounds for deletion:

    1. **Researcher citations whose quote() returned ok=False or was never
       called.** Under the v2 contract these URLs STAY in verified_citations,
       but the failure is recorded here so the rubric judge can tell which
       researcher citations the verifier could not back up.
    2. **URLs named in the verified_answer that are neither in the
       researcher's citations nor in the verifier's quote-ok set.** Same
       EXP-018 H2 signal as before — the verifier referenced a source it did
       not verify. A non-empty class-2 entry is the original H2 violation.

    Each signal carries an explicit `reason` so attribution downstream can
    tell class-1 (quote failed on a researcher URL) from class-2 (verifier
    invented a URL).
    """
    quote_ok = set(_quote_verified_urls(verifier_tool_results))
    quote_called = {
        ((r.get("args") or {}).get("url"))
        for r in verifier_tool_results
        if r.get("name") == "quote"
    }
    out: list[dict[str, str]] = []

    # Class 1: researcher citations not quote-verified. Preserve order; dedupe.
    seen: set[str] = set()
    for url in researcher_citations:
        if not isinstance(url, str) or not url or url in seen:
            continue
        seen.add(url)
        if url in quote_ok:
            continue
        if url in quote_called:
            reason = "researcher citation: quote() returned ok=False"
        else:
            reason = "researcher citation: quote() not called by verifier"
        out.append({"url": url, "reason": reason})

    # Class 2: URLs the verified_answer mentions that no one verified or cited.
    cited = set(verified_citations)
    mentioned_seen: set[str] = set()
    for raw in _URL_RE.findall(verified_answer):
        url = raw.rstrip(_TRAILING_PUNCT)
        if not url or url in mentioned_seen:
            continue
        mentioned_seen.add(url)
        if url in cited:
            continue
        out.append(
            {"url": url, "reason": "url named in verified_answer but not verified by quote()"}
        )
    return out


def _serialize_researcher_output(researcher_output: dict[str, Any]) -> str:
    """Compact prompt-side render of the researcher's payload.

    Includes the answer and the citation list, plus a short summary of the
    fetched-pages set so the model can pick reasonable substrings for quote().
    Does NOT inline the full page text — that would balloon the context window;
    `quote` reads the full text from closure-bound `tool_results` instead.
    """
    answer = researcher_output.get("answer") or ""
    citations = researcher_output.get("citations") or []
    tool_results = researcher_output.get("tool_results") or []
    fetched_urls = []
    for r in tool_results:
        if isinstance(r, dict) and r.get("name") == "fetch_url":
            url = (r.get("args") or {}).get("url")
            if isinstance(url, str) and url and url not in fetched_urls:
                fetched_urls.append(url)
    citation_lines = [f"- {c}" for c in citations] if citations else ["(none)"]
    fetched_lines = [f"- {u}" for u in fetched_urls] if fetched_urls else ["(none)"]
    parts = [
        "Researcher's answer:",
        answer,
        "",
        "Researcher's grounded citations (URLs actually fetched):",
        *citation_lines,
        "",
        "Pages the researcher fetched (use these URLs with quote):",
        *fetched_lines,
    ]
    return "\n".join(parts)


def verify(
    *,
    researcher_output: dict[str, Any],
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    max_tool_calls: int = 8,
    timeout: int = 60,
    num_ctx: int | None = None,
    litellm_key: str | None = None,
) -> dict[str, Any]:
    """Audit a researcher's answer + grounded citations.

    `researcher_output` must be the synthesizer's public return dict —
    `{answer, citations, tool_results, ...}`. The `tool_results` list is bound
    into `quote`'s impl via the closure factory in `verification_tools`; the
    LAR never sees it through `extra` or context.

    Read-only: `allow_side_effects` stays at the runtime default
    (`{read, external_read}`), so no write/irreversible class can run even if
    one were present. `litellm_key` falls back to `settings.litellm_key` when
    None — sweep callers pass it explicitly because the key arrives via
    `--key-file` and is not stamped onto Settings.
    """
    settings = get_settings()
    tools = verification_tools(researcher_output)
    res = run_agent(
        settings=settings,
        litellm_key=litellm_key or settings.litellm_key,
        model=model,
        system=_SYSTEM,
        user=_serialize_researcher_output(researcher_output),
        tools=tools,
        actor="verifier",
        # default allow_side_effects = {read, external_read}
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
        num_ctx=num_ctx,
    )
    raw_final = _final_answer(res.messages)
    researcher_citations_raw = researcher_output.get("citations") or []
    researcher_citations = [c for c in researcher_citations_raw if isinstance(c, str) and c]
    verified_citations = _verified_citations(res.tool_results, researcher_citations)

    # EXP-030 v4: strip the "Verification note:" paragraph from the answer
    # surface and persist it via deviation_signals so the judge scores the
    # researcher-content portion without the trailing audit text crowding it
    # out (`verifier_note_overshadowed` failure mode).
    answer_surface, note_text = _split_verification_note(raw_final)

    # EXP-030 v4: minimum-output gate — if the (post-strip) verifier surface
    # is shorter than the researcher's answer, fall back to the researcher's
    # answer verbatim. Compute deviations against the SURFACE that will be
    # returned so `_deviation_signals` reflects the URLs the judge actually
    # sees.
    researcher_answer_text = str(researcher_output.get("answer") or "")
    final_answer, gate_fired = _apply_min_output_gate(answer_surface, researcher_answer_text)

    deviation_signals = _deviation_signals(
        final_answer, verified_citations, res.tool_results, researcher_citations
    )
    if note_text:
        deviation_signals.append({"reason": "verification_note", "note": note_text})
    if gate_fired:
        deviation_signals.append(
            {
                "reason": "min_output_gate_fired",
                "researcher_len": str(len(researcher_answer_text.strip())),
                "verifier_surface_len": str(len(answer_surface.strip())),
            }
        )

    return {
        "verified_answer": final_answer,
        "verified_citations": verified_citations,
        # Codex verifier.py:382: when the min-output gate fires we return the
        # researcher's UNVERIFIED answer verbatim under the `verified_answer` key.
        # Expose an explicit flag so consumers never treat a gate-fallback (or a
        # surface with researcher citations none of which verified) as verified.
        "verified": (not gate_fired) and (bool(verified_citations) or not researcher_citations),
        "gate_fired": gate_fired,
        "deviation_signals": deviation_signals,
        "verification_tool_calls": res.tool_calls,
        "stop": res.stop_reason,
        # F-032 followup (2026-06-18): per-stage token totals so the
        # composition cell can aggregate them into the parent
        # experiment_runs row (H5 PARTIAL -> CONFIRMED).
        "tokens_in": res.tokens_in,
        "tokens_out": res.tokens_out,
    }
