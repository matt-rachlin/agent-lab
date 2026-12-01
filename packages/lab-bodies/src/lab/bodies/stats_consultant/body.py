"""Stats consultant body — math/stats specialist with python_consult.

See [[runbook-math-reasoning-agent-shape]] for the rationale and the
**outer generalist + inner math specialist** composition shape this body
is designed for. The body is intentionally narrow: one model, one tool
(``python_consult``), one return shape (:class:`StatsConsultation`).

Two execution modes are supported:

1. ``"tool"`` — classic structured tool-call loop via
   :func:`lab.platform.agent_runtime.run_agent`. Requires the underlying
   model to support OpenAI-style ``tools`` schema (most cloud models do;
   the local 7B math models on ollama-hub do NOT — they 500 with
   ``does not support tools``).
2. ``"prompt"`` — TIR-via-prompt-parsing fallback. The model is asked,
   in plain prose, to emit ``<python>...</python>`` blocks. After each
   assistant message the body parses the block out, executes it via the
   existing ``python_consult`` tool (no-fs sandbox), and re-prompts the
   model with the stdout. This is the pre-MCP TIR pattern; it works on
   any chat model that can follow instructions, but the audit trail is
   weaker (no structured tool-call events, only message bodies).

``mode="auto"`` (the default) tries ``"tool"`` first and falls back to
``"prompt"`` on the specific ``does not support tools`` 500 from
Ollama / LiteLLM. The fallback is sticky for the duration of the call
but does not persist across calls.

The body parses the final assistant message for a JSON block matching
the :class:`StatsConsultation` schema; if no clean JSON is found, the
fields are best-effort-extracted from prose and ``confidence`` is set
to 0.0 to flag the partial result.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.bodies.stats_consultant.tools import consult_tools, python_consult
from lab.core.llm import call_litellm_chat
from lab.core.settings import get_settings
from lab.platform.agent_runtime import run_agent
from lab.platform.composition import Verdict, VerifierBackend

_PIPELINE_STAGES = ["stats_consultant", VERIFIER_STAGE]
_NUMBER_RE = re.compile(r"(?<![\w.])-?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?(?![\w.])")

#: Default math model — see plan-master-2026-06-17 §12. Wave-2 default
#: is the HF GGUF Qwen2.5-Math-7B-Instruct mirror via bartowski (works
#: with both tool-mode if the proxy accepts it AND prompt-parsing mode).
DEFAULT_MODEL = "qwen2.5-math-7b"

#: Execution mode for :func:`consult`. ``"auto"`` tries tool-mode first
#: and falls back to ``"prompt"`` on the Ollama ``does not support tools``
#: error; ``"tool"`` forces structured tool-call mode (raises on failure);
#: ``"prompt"`` skips the tool path entirely.
ConsultMode = Literal["auto", "tool", "prompt"]

_SYSTEM = """You are the lab's statistical consultant. You are called by a \
generalist agent that has a math/stats sub-question. Your job is to ANSWER \
the sub-question with a structured, defensible interpretation.

Method:
1. Pick the right statistical test for the question. Paired vs unpaired. \
Parametric (t-test) vs nonparametric (Mann-Whitney). One- vs two-sided. \
Default to two-sided unless the question's directionality is clear.
2. State what assumptions the test requires.
3. Use the `python_consult` tool to compute the result. scipy.stats and \
numpy are available. Print enough to stdout to interpret (statistic, p-value, \
CI if relevant).
4. Interpret in context: effect size, sample size, post-hoc power. A small \
p-value with N=8 and effect 0.2 is noise, not signal — say so.
5. Return your final answer as a SINGLE JSON object on its own line, with \
NO surrounding text or markdown. Schema:

  {
    "test_used": "string — the test name you applied",
    "result": {
      "statistic": number | null,
      "p_value": number | null,
      "ci_low": number | null,
      "ci_high": number | null,
      "effect_size": number | null
    },
    "interpretation": "one short paragraph in plain English",
    "assumptions_checked": ["list of assumption strings"],
    "confidence": number between 0 and 1 — your self-assessed confidence
  }

Be brief but honest. If the question doesn't have enough information to \
answer, set confidence low and say what's missing in the interpretation."""


#: Prompt-mode system message — asks the model for ``<python>…</python>``
#: blocks instead of tool calls. We avoid ```python fences because most
#: math models emit ```python by default for CoT examples and we want a
#: distinct signal that the block should be EXECUTED, not displayed.
_PROMPT_SYSTEM = """You are the lab's statistical consultant. You are called \
by a generalist agent that has a math/stats sub-question. Your job is to \
ANSWER the sub-question with a structured, defensible interpretation.

Method:
1. Pick the right statistical test for the question. Paired vs unpaired. \
Parametric (t-test) vs nonparametric (Mann-Whitney). One- vs two-sided. \
Default to two-sided unless the question's directionality is clear.
2. State what assumptions the test requires.
3. To COMPUTE a result, emit a single Python block delimited by \
`<python>` and `</python>` tags. scipy.stats and numpy are available. \
Print enough to stdout to interpret (statistic, p-value, CI if relevant). \
The user will reply with the program's stdout/stderr. Do NOT use ```python \
fences for code you want executed — only `<python>...</python>` is run.
4. Interpret in context: effect size, sample size, post-hoc power. A small \
p-value with N=8 and effect 0.2 is noise, not signal — say so.
5. When you are ready to ANSWER (after you have seen the necessary numerical \
output), emit a SINGLE JSON object on its own line, with NO surrounding text \
or markdown and NO `<python>` block. Schema:

  {
    "test_used": "string — the test name you applied",
    "result": {
      "statistic": number | null,
      "p_value": number | null,
      "ci_low": number | null,
      "ci_high": number | null,
      "effect_size": number | null
    },
    "interpretation": "one short paragraph in plain English",
    "assumptions_checked": ["list of assumption strings"],
    "confidence": number between 0 and 1 — your self-assessed confidence
  }

A response that contains a `<python>` block will be executed and you will be \
re-prompted with the stdout. A response without a `<python>` block but with \
a valid JSON answer terminates the loop. Be brief but honest."""


#: Regex matching a single ``<python>…</python>`` block. Tolerates leading
#: whitespace on either tag and an optional language hint after ``<python``
#: (e.g. ``<python lang="3">``). Greedy across newlines but lazy across blocks
#: so the FIRST block in the message wins.
_PY_BLOCK_RE = re.compile(r"<python\b[^>]*>(.*?)</python>", re.DOTALL | re.IGNORECASE)


@dataclass
class StatsConsultation:
    """Structured output of :func:`consult`.

    ``confidence == 0.0`` means the parser fell back to best-effort prose
    extraction (no clean JSON in the model's final message). Caller should
    treat the result as advisory, not authoritative.

    ``mode`` records which execution path produced the result
    (``"tool"`` or ``"prompt"``) so callers can attribute downstream
    behavior to the path that ran.
    """

    test_used: str
    result: dict[str, Any]
    interpretation: str
    assumptions_checked: list[str] = field(default_factory=list)
    confidence: float = 0.0
    tool_calls: int = 0
    stop: str = ""
    raw_answer: str = ""
    mode: str = ""
    verifier_verdict: Verdict | None = None


def _stats_verifier_backend(tool_results: list[dict[str, Any]]) -> VerifierBackend:
    """Ground emitted result numbers in successful ``python_consult`` output."""
    successful_stdout: list[str] = []
    for item in tool_results:
        result = item.get("result")
        if (
            item.get("name") == "python_consult"
            and isinstance(result, dict)
            and result.get("exit_code") == 0
            and not result.get("timed_out")
        ):
            successful_stdout.append(str(result.get("stdout") or ""))
    grounded = {float(value) for value in _NUMBER_RE.findall("\n".join(successful_stdout))}

    def backend(claim: str, _context: str) -> Verdict:
        claimed = {float(value) for value in _NUMBER_RE.findall(claim)}
        if not claimed:
            return Verdict(valid=False, reason="consultation emitted no numeric result")
        missing = sorted(value for value in claimed if value not in grounded)
        if missing:
            return Verdict(valid=False, reason=f"ungrounded result values: {missing}")
        return Verdict(valid=True, reason=f"all {len(claimed)} result value(s) match tool output")

    return backend


def _verify_consultation(
    parsed: StatsConsultation, tool_results: list[dict[str, Any]]
) -> StatsConsultation:
    parsed.verifier_verdict = verify_emission(
        backend=_stats_verifier_backend(tool_results),
        claim=json.dumps(parsed.result, sort_keys=True, default=str),
        context=parsed.interpretation,
    )
    return parsed


def _final_assistant_text(messages: list[dict[str, Any]]) -> str:
    """The last assistant message with text content."""
    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
    return ""


def _extract_json_block(text: str) -> dict[str, Any] | None:
    """Find the LAST top-level ``{...}`` block in ``text`` and parse it.

    Order matters: the model is told to put the JSON on its own line at the
    end, but reasoning models often emit a chain-of-thought block first that
    may include ``{example}`` snippets. The LAST balanced ``{...}`` is the
    closing structured answer.
    """
    if not text:
        return None
    # Strip ```json fences if present.
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidates: list[str] = []
    if fenced:
        candidates.append(fenced.group(1))
    # All balanced {...} blocks (greedy from each opening brace).
    depth = 0
    start: int | None = None
    spans: list[tuple[int, int]] = []
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    spans.append((start, i + 1))
                    start = None
    for s, e in reversed(spans):
        candidates.append(text[s:e])
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "interpretation" in obj:
            return obj
    return None


def _parse_consultation(answer: str) -> StatsConsultation:
    """Parse the model's final message into a :class:`StatsConsultation`.

    On clean JSON, ``confidence`` reflects the model's self-report. On
    fallback parse, ``confidence`` is forced to 0.0 to flag the partial
    extraction.
    """
    obj = _extract_json_block(answer)
    if obj is not None:
        result_field = obj.get("result")
        return StatsConsultation(
            test_used=str(obj.get("test_used") or ""),
            result=dict(result_field) if isinstance(result_field, dict) else {},
            interpretation=str(obj.get("interpretation") or ""),
            assumptions_checked=[str(a) for a in (obj.get("assumptions_checked") or [])],
            confidence=float(obj.get("confidence") or 0.0),
            raw_answer=answer,
        )
    # Fallback: stuff the whole answer into interpretation, flag low confidence.
    return StatsConsultation(
        test_used="",
        result={},
        interpretation=answer,
        assumptions_checked=[],
        confidence=0.0,
        raw_answer=answer,
    )


def _extract_python_block(text: str) -> str | None:
    """Return the FIRST ``<python>…</python>`` block in ``text``, or None.

    Lazy across blocks: if the model emits two blocks in one message (rare),
    only the first is executed. Stripped of leading/trailing whitespace.
    """
    if not text:
        return None
    m = _PY_BLOCK_RE.search(text)
    if not m:
        return None
    code = m.group(1).strip()
    return code or None


def _format_tool_result(res: dict[str, Any]) -> str:
    """Render a ``python_consult`` result for the next user message."""
    stdout = res.get("stdout", "") or ""
    stderr = res.get("stderr", "") or ""
    exit_code = res.get("exit_code", 0)
    timed_out = res.get("timed_out", False)
    parts = [f"exit_code={exit_code}"]
    if timed_out:
        parts.append("(timed out)")
    if stdout:
        # Truncate aggressively — the math model needs the answer, not a log.
        parts.append("stdout:\n" + stdout[:4000])
    if stderr:
        parts.append("stderr:\n" + stderr[:1000])
    return "\n".join(parts)


def _is_tool_unsupported_error(exc: BaseException) -> bool:
    """True if ``exc`` is an Ollama / LiteLLM ``does not support tools`` 500.

    The error surface is: ``httpx.HTTPStatusError`` whose response body
    contains ``does not support tools`` (Ollama) or ``tool calls are not
    supported`` (LiteLLM variants). Matches case-insensitively against the
    body or the message attribute. Any other HTTP error falls through.
    """
    if not isinstance(exc, httpx.HTTPStatusError):
        return False
    try:
        body = exc.response.text or ""
    except Exception:
        body = ""
    msg = (str(exc) or "") + " " + body
    needles = ("does not support tools", "tool calls are not supported")
    msg_lc = msg.lower()
    return any(n in msg_lc for n in needles)


def _consult_via_tool(
    *,
    question: str,
    data: dict[str, list[float]] | None,
    model: str,
    max_tool_calls: int,
    timeout: int,
    litellm_key: str,
) -> StatsConsultation:
    """Tool-mode loop: lets the runtime dispatch ``python_consult`` calls."""
    settings = get_settings()
    user_parts = [f"Sub-question: {question.strip()}"]
    if data:
        data_blob = json.dumps(data, sort_keys=True)
        user_parts.append(f"Data arrays (JSON): {data_blob}")
        user_parts.append(
            "Use python_consult to load these arrays and run the test, then return the JSON answer."
        )
    else:
        user_parts.append(
            "No data provided; answer as a methodology/design question. Return the JSON answer."
        )
    user = "\n\n".join(user_parts)

    res = run_agent(
        settings=settings,
        litellm_key=litellm_key,
        model=model,
        system=_SYSTEM,
        user=user,
        tools=consult_tools(),
        actor="stats_consultant",
        # Default {read, external_read} is fine; python_consult is "read".
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
    )
    answer = _final_assistant_text(res.messages)
    parsed = _parse_consultation(answer)
    parsed.tool_calls = res.tool_calls
    parsed.stop = res.stop_reason
    parsed.mode = "tool"
    return _verify_consultation(parsed, res.tool_results)


def _consult_via_prompt_parsing(
    *,
    question: str,
    data: dict[str, list[float]] | None,
    model: str,
    max_iterations: int,
    timeout: int,
    litellm_key: str,
    per_call_python_timeout: int = 20,
) -> StatsConsultation:
    """Prompt-mode loop: parses ``<python>…</python>`` from each turn.

    Each iteration:
    1. Send the current message history to the model.
    2. If the response contains a ``<python>`` block, execute it via
       :func:`python_consult`, append the assistant message + a user
       message carrying the stdout/stderr, and continue.
    3. Otherwise, treat the response as the final answer and parse JSON.

    Capped at ``max_iterations`` iterations (default 8 per the runbook).
    On exhaustion, the last assistant message is parsed as the answer
    (``confidence=0.0`` if no JSON survived).
    """
    settings = get_settings()
    user_parts = [f"Sub-question: {question.strip()}"]
    if data:
        data_blob = json.dumps(data, sort_keys=True)
        user_parts.append(f"Data arrays (JSON): {data_blob}")
        user_parts.append(
            "Emit a single `<python>...</python>` block that loads these arrays "
            "and runs the test; the system will reply with the stdout. Then "
            "return the JSON answer."
        )
    else:
        user_parts.append(
            "No data provided; answer as a methodology/design question. "
            "You may emit `<python>...</python>` blocks for any computations "
            "(power, sample-size derivations). Return the JSON answer when ready."
        )
    user = "\n\n".join(user_parts)

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _PROMPT_SYSTEM},
        {"role": "user", "content": user},
    ]
    tool_calls = 0
    tool_results: list[dict[str, Any]] = []
    stop_reason = "max_iterations"
    last_assistant_text = ""

    for _ in range(max_iterations):
        try:
            resp_json, _ = call_litellm_chat(
                settings=settings,
                litellm_key=litellm_key,
                model=model,
                messages=messages,
                temperature=0.0,
                timeout=timeout,
            )
        except httpx.HTTPStatusError as exc:
            # Network / model error inside the prompt loop is fatal — there
            # is no further fallback. Surface as low-confidence result so the
            # caller can decide whether to retry.
            stop_reason = f"http_error:{exc.response.status_code}"
            last_assistant_text = ""
            break

        choices = resp_json.get("choices") or []
        if not choices:
            stop_reason = "no_choices"
            break
        message = choices[0].get("message") or {}
        content = message.get("content")
        if not isinstance(content, str):
            content = ""
        last_assistant_text = content
        messages.append({"role": "assistant", "content": content})

        py_code = _extract_python_block(content)
        if py_code is None:
            stop_reason = "stop"
            break

        tool_calls += 1
        try:
            tool_res = python_consult(code=py_code, timeout_sec=per_call_python_timeout)
        except Exception as exc:
            tool_res = {
                "stdout": "",
                "stderr": f"python_consult error: {exc!r}",
                "exit_code": 2,
                "timed_out": False,
            }
        tool_results.append({"name": "python_consult", "result": tool_res})
        messages.append({"role": "user", "content": _format_tool_result(tool_res)})

    parsed = _parse_consultation(last_assistant_text)
    parsed.tool_calls = tool_calls
    parsed.stop = stop_reason
    parsed.mode = "prompt"
    return _verify_consultation(parsed, tool_results)


def consult(
    *,
    question: str,
    data: dict[str, list[float]] | None = None,
    model: str = DEFAULT_MODEL,
    max_tool_calls: int = 8,
    # EXP-065d/2026-07-05: 60s timed out on every seed even with no other
    # containers contending for the LiteLLM proxy. python_consult's own
    # per-call budget (20s) times max_tool_calls=8 alone can exceed 60s, so
    # the outer budget was tighter than what the tool surface allows.
    timeout: int = 120,
    litellm_key: str | None = None,
    mode: ConsultMode = "auto",
) -> StatsConsultation:
    """Run a math/stats sub-question through a TIR math model.

    Args:
        question: Natural-language statistical question, e.g.
            ``"Is the difference between arm A (mean=0.25, N=8) and arm B
            (mean=0.18, N=8) significantly nonzero given paired seeds?"``
        data: Optional ``{label: [values]}`` arrays. When provided, the
            user message embeds them so the model can run a real test
            via ``python_consult``. ``None`` for design questions
            ("how many seeds do I need for 80% power?").
        model: LiteLLM model id. Defaults to ``qwen2.5-math-7b`` (HF GGUF
            bartowski mirror); mathstral / deepseek-r1 are alternates per
            the runbook (only usable in ``mode="prompt"``).
        max_tool_calls: Cap on ``python_consult`` invocations / prompt
            iterations.
        timeout: Per-LLM-call wall-clock timeout in seconds.
        litellm_key: Override the settings key. Sweep contexts pass
            ``--key-file`` and need this.
        mode: ``"auto"`` (default) tries tool-mode and falls back to
            prompt-parsing on Ollama's ``does not support tools`` error.
            ``"tool"`` forces tool-mode; ``"prompt"`` skips it.

    Returns:
        :class:`StatsConsultation`. ``confidence == 0.0`` means the
        parser fell back to prose extraction (no clean JSON) — caller
        should treat the result as advisory. ``mode`` field records
        which path actually produced the result.
    """
    assert_verifier_wired(body_name="stats_consultant", stages=_PIPELINE_STAGES)
    settings = get_settings()
    key = litellm_key or settings.litellm_key

    if mode == "prompt":
        return _consult_via_prompt_parsing(
            question=question,
            data=data,
            model=model,
            max_iterations=max_tool_calls,
            timeout=timeout,
            litellm_key=key,
        )
    if mode == "tool":
        return _consult_via_tool(
            question=question,
            data=data,
            model=model,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            litellm_key=key,
        )
    # mode == "auto": try tool, fall back to prompt on the specific error.
    try:
        return _consult_via_tool(
            question=question,
            data=data,
            model=model,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            litellm_key=key,
        )
    except httpx.HTTPStatusError as exc:
        if not _is_tool_unsupported_error(exc):
            raise
        # Fall through to prompt-parsing.
    return _consult_via_prompt_parsing(
        question=question,
        data=data,
        model=model,
        max_iterations=max_tool_calls,
        timeout=timeout,
        litellm_key=key,
    )
