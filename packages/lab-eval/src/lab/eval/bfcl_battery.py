"""Live BFCL refutation battery for the ADR-008 verifier (Stage 0b #9).

Deliberately an INDEPENDENT execution + grading path from the production sweep
runner — re-grading through different code is itself a battery requirement. Runs
the subject across seeds + prompt variants plus class-spanning anchors, and
returns a BatteryResult for lab.platform.verifier.verdict(). v0 thresholds are
documented inline and tunable.

Per-model harness (added 2026-06-28): when the model has a registered
``lab.platform.model_harness`` entry (currently glm-5.2-cloud,
gpt-oss-120b-cloud, devstral-24b-local), the call goes through
``call_via_harness`` so the model's native decoding-surface knobs are
applied correctly — the F-037 retraction was exactly the bug class this
shape prevents. Models without a registered harness use the existing
``call_litellm_chat`` fall-back unchanged.
"""

from __future__ import annotations

import logging
import statistics
from dataclasses import dataclass
from typing import Any

import httpx

from lab.core.llm import call_litellm_chat
from lab.core.prompt_variants import BFCL_SYSTEM_PROMPT_VARIANTS as _VARIANTS
from lab.core.settings import get_settings
from lab.eval.external.bfcl import grade_bfcl_response, load_bfcl_tasks
from lab.platform.litellm_client import call_via_harness
from lab.platform.model_harness import ToolCall, list_harnesses
from lab.platform.model_harness import get_harness as _get_harness
from lab.platform.verifier import BatteryResult

_CALL_ERRORS = (httpx.HTTPError, OSError, KeyError, ValueError, TypeError, RuntimeError)

_log = logging.getLogger(__name__)


def _tool_choice_for(model: str) -> str:
    """Per-model tool_choice (the F-017 fix): 'required' wherever the backend
    supports it, 'auto' only for Ollama-served models which reject 'required'."""
    import psycopg

    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT backend FROM models WHERE litellm_id = %s LIMIT 1", (model,))
        row = cur.fetchone()
    backend = (row[0] if row else "") or ""
    return "auto" if "ollama" in backend.lower() else "required"


@dataclass
class _Task:
    input: str
    system: str
    tools: list[dict[str, Any]]
    raw_functions: list[dict[str, Any]]
    ground_truth: list[dict[str, Any]]
    category: str


def _load(n: int) -> list[_Task]:
    cats = ["simple", "multiple", "parallel", "parallel_multiple"]
    # CEIL, not floor: with floor(n/len(cats)) a request for n=30 over 4
    # categories loaded only 7*4=28 tasks and silently under-delivered
    # (audit correctness #19). Ceil over-loads per category; we then round-robin
    # down to EXACTLY n, keeping the categories balanced.
    per = max(1, -(-n // len(cats)))
    by_cat: dict[str, list[_Task]] = {c: [] for c in cats}
    for t in load_bfcl_tasks(cats, limit_per_category=per):
        r = t.rubric
        task = _Task(
            input=t.input,
            system=t.system or "",
            tools=list(t.tools or []),
            raw_functions=list(getattr(r, "raw_functions", []) or []),
            ground_truth=list(getattr(r, "ground_truth", []) or []),
            category=str(getattr(r, "bfcl_category", "simple")),
        )
        by_cat.setdefault(task.category, []).append(task)
    # Round-robin across categories until we reach n (or exhaust all tasks).
    out: list[_Task] = []
    while len(out) < n:
        progressed = False
        for c in cats:
            bucket = by_cat.get(c)
            if bucket:
                out.append(bucket.pop(0))
                progressed = True
                if len(out) >= n:
                    break
        if not progressed:
            break
    if len(out) < n:
        _log.warning("bfcl battery: requested %d tasks but only %d available", n, len(out))
    return out


def _extract_calls(resp: dict[str, Any]) -> list[dict[str, Any]]:
    msg = ((resp.get("choices") or [{}])[0]).get("message") or {}
    calls = msg.get("tool_calls") or []
    return calls if isinstance(calls, list) else []


def _harness_calls_to_openai_shape(tool_calls: tuple[ToolCall, ...]) -> list[dict[str, Any]]:
    """Convert harness ParsedResponse.tool_calls back to the raw OpenAI dict
    shape that grade_bfcl_response + _independent_grade expect."""
    return [
        {
            "id": tc.id,
            "type": "function",
            "function": {"name": tc.name, "arguments": tc.arguments},
        }
        for tc in tool_calls
    ]


def _independent_grade(
    tool_calls: list[dict[str, Any]], ground_truth: list[dict[str, Any]]
) -> bool:
    """2nd, independent re-grade path: did the model call the expected function
    name(s)? Name-match only — intentionally simpler than the AST checker, to
    surface checker-specific artefacts."""
    if not tool_calls or not ground_truth:
        return False
    called: set[str] = set()
    for tc in tool_calls:
        fn = tc.get("function") if isinstance(tc, dict) else None
        if isinstance(fn, dict) and fn.get("name"):
            called.add(str(fn["name"]))
    expected: set[str] = set()
    for gt in ground_truth:
        if isinstance(gt, dict):
            expected.update(str(k) for k in gt)
    return bool(expected) and expected.issubset(called)


def _call(
    settings: Any, key: str, model: str, task: _Task, *, seed: int, system: str, tool_choice: str
) -> tuple[bool, bool, bool, bool]:
    """Returns (ast_pass, indep_pass, emitted, infra_error).

    ``infra_error`` is True when the CALL itself failed (transport/HTTP/OS
    error, malformed response) — a lab-infrastructure fault, NOT the model
    getting the answer wrong. Callers must EXCLUDE infra-errored calls from the
    accuracy/emission aggregates and count them separately (audit correctness
    #19): a proxy timeout previously scored the model 0, indistinguishable from
    a genuine wrong answer, and dragged the battery verdict down.

    Routes through the per-model harness when one is registered for
    ``model`` (see ``lab.platform.model_harness``). Falls back to the
    raw ``call_litellm_chat`` path for unregistered models — most of
    the lab's roster, which is fine; the harness layer is opt-in and
    grows model-by-model.
    """
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": task.input},
    ]
    try:
        if model in list_harnesses():
            parsed, _ = call_via_harness(
                harness=_get_harness(model),
                actor="bfcl_battery",
                purpose="ADR-008 verifier",
                messages=messages,
                tools=task.tools or None,
                tool_choice=tool_choice,
                max_tokens=2048,
                temperature=0.0,
                seed=seed,
                timeout_sec=120,
                api_key=key,
                url=settings.litellm_url,
            )
            calls = _harness_calls_to_openai_shape(parsed.tool_calls)
        else:
            resp, _ = call_litellm_chat(
                settings=settings,
                litellm_key=key,
                model=model,
                messages=messages,
                temperature=0.0,
                top_p=1.0,
                max_tokens=2048,
                tools=task.tools or None,
                tool_choice=tool_choice,
                extra={"seed": seed},
                timeout=120,
            )
            calls = _extract_calls(resp)
    except _CALL_ERRORS as exc:
        _log.warning("bfcl battery: infra error calling model=%s seed=%d: %s", model, seed, exc)
        return (False, False, False, True)
    grade = grade_bfcl_response(
        raw_functions=task.raw_functions,
        ground_truth=task.ground_truth,
        tool_calls=calls,
        category=task.category,
    )
    return (
        bool(grade.get("valid")),
        _independent_grade(calls, task.ground_truth),
        bool(calls),
        False,
    )


def _acc(flags: list[bool]) -> float:
    return (sum(flags) / len(flags)) if flags else 0.0


def run_bfcl_battery(
    *,
    subject: str,
    subject_tool_choice: str,
    anchors_by_class: dict[str, list[str]],
    n_tasks: int = 30,
    seeds: int = 16,
    variants: int = 5,
) -> BatteryResult:
    settings = get_settings()
    key = settings.litellm_key
    tasks = _load(n_tasks)

    # Infra errors (transport/HTTP/OS) are EXCLUDED from every rate below and
    # tallied here so a flaky proxy cannot masquerade as model unreliability.
    infra_errors = 0

    per_seed_acc: list[float] = []
    regrade_pairs: list[bool] = []
    for s in range(1, seeds + 1):
        passes: list[bool] = []
        for t in tasks:
            ast, indep, _, infra = _call(
                settings, key, subject, t, seed=s, system=t.system, tool_choice=subject_tool_choice
            )
            if infra:
                infra_errors += 1
                continue
            passes.append(ast)
            regrade_pairs.append(ast == indep)
        per_seed_acc.append(_acc(passes))

    per_variant_acc: list[float] = []
    for v in _VARIANTS[:variants]:
        passes = []
        for t in tasks:
            ast, indep, _, infra = _call(
                settings, key, subject, t, seed=1, system=v, tool_choice=subject_tool_choice
            )
            if infra:
                infra_errors += 1
                continue
            passes.append(ast)
            regrade_pairs.append(ast == indep)
        per_variant_acc.append(_acc(passes))

    anchors_per_class: dict[str, int] = {}
    class_emission: dict[str, float] = {}
    for cls, models in anchors_by_class.items():
        anchors_per_class[cls] = len(models)
        emit_rates: list[float] = []
        for m in models:
            tc = _tool_choice_for(m)
            flags: list[bool] = []
            for t in tasks:
                _ast, _indep, emitted, infra = _call(
                    settings, key, m, t, seed=1, system=t.system, tool_choice=tc
                )
                if infra:
                    infra_errors += 1
                    continue
                flags.append(emitted)
            emit_rates.append(_acc(flags))
        class_emission[cls] = statistics.mean(emit_rates) if emit_rates else 0.0

    if infra_errors:
        _log.warning(
            "bfcl battery: excluded %d infra-errored call(s) from all rates "
            "(transport/proxy faults, not model failures)",
            infra_errors,
        )

    seed_spread = (max(per_seed_acc) - min(per_seed_acc)) if per_seed_acc else 1.0
    variant_spread = (max(per_variant_acc) - min(per_variant_acc)) if per_variant_acc else 1.0
    return BatteryResult(
        n_seeds=seeds,
        seed_effect_holds=seed_spread <= 0.05,
        n_prompt_variants=variants,
        variant_effect_holds=variant_spread <= 0.15,
        n_regrade_paths=2,
        regraders_agree=_acc(regrade_pairs) >= 0.90,
        anchors_per_class=anchors_per_class,
        anchor_consistent=len(class_emission) >= 2
        and all(e > 0.5 for e in class_emission.values()),
    )
