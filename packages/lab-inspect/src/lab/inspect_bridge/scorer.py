"""Inspect Scorers for agent runs (Phase 6e).

Four scorer factories — each is an Inspect `@scorer` so the harness
records its value per-cell:

  * `end_state(predicate)` — checks post-run workspace files or DB state
    against a small predicate schema (`workspace_file_equals`,
    `workspace_file_contains`, `workspace_file_exists`, `db_query`,
    `integration_pytest` — a HIDDEN cross-file pytest gate run outside the
    agent's editable workspace; see `_eval_integration_pytest`).
  * `tool_correctness()` — given a `TaskRubric` of type `tool_call`,
    asserts the agent actually invoked `target_tool` with a superset
    of `expected_args`.
  * `budget_respected()` — `actual_turns ≤ max_turns AND tool_call_count
    ≤ tool_budget AND terminated_reason ∉ {budget_exhausted,
    max_turns_reached}`.
  * `trajectory_judge(judge_model)` — LLM-as-judge over the full
    trajectory; wraps `lab.eval.judge.make_judge` (no position-swap;
    there is no A/B here). Returns NOANSWER on judge transport failure
    rather than scoring 0 — silence on a flaky judge is louder than a
    fake fail.

Each scorer reads the lab `Task` from `state.metadata["lab_task"]` and
the per-turn trajectory from `state.metadata["lab_agent"]`. Workspace
contents come from `state.metadata["lab_agent"]["workspace_snapshot"]`
which the solver writes before its sandbox tears down (the sandbox is
gone by the time scoring runs — see solver.py).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import psycopg
from inspect_ai.scorer import NOANSWER, Score, Scorer, Target, mean, scorer
from inspect_ai.solver import TaskState

from lab.core.settings import get_settings
from lab.eval._judge_family import warn_if_same_family
from lab.eval.judge import run_judge

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _get_lab_task(state: TaskState) -> Any:
    """Pull the lab Task off `state.metadata`. Raises if missing."""

    md = state.metadata or {}
    task = md.get("lab_task")
    if task is None:
        raise RuntimeError("scorer invoked without 'lab_task' in state.metadata")
    return task


def _get_lab_agent(state: TaskState) -> dict[str, Any]:
    """Pull the trajectory dict off `state.metadata`."""

    md = state.metadata or {}
    return md.get("lab_agent") or {}


def _decode_snapshot(snapshot: dict[str, Any] | None, path: str) -> bytes | None:
    """Resolve a path from the workspace snapshot.

    The solver stashes bytes (or `None`) under `lab_agent.workspace_snapshot`.
    On the round-trip through Inspect's log serialisation, bytes may
    survive as bytes OR be coerced to a base64-ish string — we accept both
    and return `None` if the path isn't present.
    """

    if not snapshot:
        return None
    if path not in snapshot:
        # tolerate leading-slash mismatch
        alt = path.lstrip("/")
        if alt not in snapshot:
            return None
        path = alt
    value = snapshot[path]
    if value is None:
        return None
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("utf-8", errors="replace")
    # Anything else — try to coerce
    return str(value).encode("utf-8", errors="replace")


_WRITE_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|COPY)\b",
    re.IGNORECASE,
)


def _looks_like_write(query: str) -> bool:
    """Defensive check: refuse to run a 'read-only' predicate that contains writes."""

    return bool(_WRITE_RE.search(query))


def _eval_workspace_predicate(
    predicate: dict[str, Any], snapshot: dict[str, Any] | None
) -> tuple[float, str]:
    """Evaluate a `workspace_file_*` predicate against the snapshot.

    Returns (score, explanation). Score is 1.0 on pass, 0.0 on fail.
    """

    ptype = predicate.get("type")
    path = predicate.get("path")
    if not path or not isinstance(path, str):
        return 0.0, f"predicate {ptype!r} missing required 'path'"

    body = _decode_snapshot(snapshot, path)

    if ptype == "workspace_file_exists":
        if body is None:
            return 0.0, f"file {path!r} not present in workspace"
        return 1.0, f"file {path!r} present ({len(body)} bytes)"

    if ptype == "workspace_file_equals":
        expected = predicate.get("expected")
        if expected is None:
            return 0.0, "predicate missing 'expected'"
        if body is None:
            return 0.0, f"file {path!r} not present"
        expected_bytes = expected.encode("utf-8") if isinstance(expected, str) else expected
        # If predicate has case_sensitive=False, compare case-insensitively.
        case_sensitive = predicate.get("case_sensitive", True)
        if not case_sensitive:
            ok = body.decode(errors="replace").strip().lower() == (
                expected_bytes.decode(errors="replace").strip().lower()
            )
        else:
            ok = body.strip() == expected_bytes.strip()
        if ok:
            return 1.0, f"file {path!r} matched expected"
        return (
            0.0,
            f"file {path!r} did not match expected "
            f"(got {body[:80]!r}, expected {expected_bytes[:80]!r})",
        )

    if ptype == "workspace_file_contains":
        substring = predicate.get("substring")
        if substring is None:
            return 0.0, "predicate missing 'substring'"
        if body is None:
            return 0.0, f"file {path!r} not present"
        text = body.decode("utf-8", errors="replace")
        needle = substring if isinstance(substring, str) else substring.decode("utf-8")
        case_sensitive = predicate.get("case_sensitive", True)
        ok = (needle in text) if case_sensitive else (needle.lower() in text.lower())
        if ok:
            return 1.0, f"file {path!r} contained {needle!r}"
        return 0.0, f"file {path!r} did not contain {needle!r}"

    return 0.0, f"unknown workspace predicate type {ptype!r}"


def _eval_db_predicate(predicate: dict[str, Any]) -> tuple[float, str]:
    """Run a `db_query` predicate against Postgres."""

    query = predicate.get("query")
    if not query or not isinstance(query, str):
        return 0.0, "db_query predicate missing 'query'"
    if _looks_like_write(query):
        return 0.0, "db_query predicate rejected: contains write-like keywords"
    expects_rows = predicate.get("expects_rows")
    try:
        with (
            psycopg.connect(get_settings().pg_dsn) as conn,
            conn.cursor() as cur,
        ):
            # `query` is config-supplied (predicate from task spec), so it's
            # `str`, not `LiteralString` — psycopg's Query type uses
            # LiteralString to prevent SQL injection at the type level. Pass
            # bytes (also accepted as Query) after validating with
            # `_looks_like_write` above; pyright now accepts the call.
            cur.execute(query.encode("utf-8"))
            rows = cur.fetchall()
    except Exception as exc:
        return 0.0, f"db_query failed: {type(exc).__name__}: {exc}"
    n = len(rows)
    if expects_rows is None:
        # Pass if any row came back.
        if n >= 1:
            return 1.0, f"db_query returned {n} row(s)"
        return 0.0, "db_query returned no rows"
    if int(expects_rows) == n:
        return 1.0, f"db_query returned exactly {n} row(s) (expected)"
    return 0.0, f"db_query returned {n} row(s); expected {expects_rows}"


# ---------------------------------------------------------------------------
# integration_pytest — the agent-invisible, cross-file end-state gate (EXP-072)
# ---------------------------------------------------------------------------

# Produced code executes at score time, so bound the wall-clock and the log
# tail we persist. Defaults are conservative; a task may raise `timeout_sec`.
_PYTEST_TIMEOUT_DEFAULT = 120
_PYTEST_OUTPUT_CAP = 2400


def _eval_integration_pytest(
    predicate: dict[str, Any], snapshot: dict[str, Any] | None
) -> tuple[float, str]:
    """Run a HIDDEN pytest suite against the agent's multi-file result.

    The central anti-reward-hacking control for EXP-072 (METR: 43x more hacking
    when the scorer is visible). The pytest files live under
    ``predicate['scorer_files']`` — carried in the task's ``success_predicate``,
    NOT in ``sandbox.workspace_files`` — so they are never mounted into the
    agent's container and the agent can neither read nor edit them. At score
    time we materialise, in a throwaway host tempdir *outside* the agent's
    (already torn-down) editable workspace:

      1. the agent's snapshotted files (``predicate['workspace_paths']``), and
      2. the hidden scorer files,

    then run ``python -m pytest``. Pass iff exit code 0. The tests are written
    to probe cross-file INTEGRATION — a locally-plausible but globally-wrong
    change (e.g. a signature edit not propagated to a caller) fails here even
    though each file parses in isolation.

    Schema::

        type: integration_pytest
        workspace_paths: [ "src/a.py", "src/b.py", ... ]   # agent-editable
        scorer_files: { "test_integration.py": "<pytest source>", ... }  # hidden
        timeout_sec: 120                                    # optional

    Returns ``(score, explanation)`` — 1.0 pass / 0.0 fail.
    """

    scorer_files = predicate.get("scorer_files")
    if not isinstance(scorer_files, dict) or not scorer_files:
        return 0.0, "integration_pytest predicate requires a non-empty 'scorer_files' mapping"
    workspace_paths = predicate.get("workspace_paths")
    if not isinstance(workspace_paths, list) or not workspace_paths:
        return 0.0, "integration_pytest predicate requires a non-empty 'workspace_paths' list"

    # Hard guard: a scorer file must never share a path with an agent-editable
    # file, or the agent could overwrite the scorer through its normal tools.
    overlap = sorted(set(scorer_files) & {p for p in workspace_paths if isinstance(p, str)})
    if overlap:
        return (
            0.0,
            f"integration_pytest misconfigured: scorer_files overlap workspace_paths {overlap} "
            "(the agent could overwrite the scorer)",
        )

    timeout_sec = int(predicate.get("timeout_sec") or _PYTEST_TIMEOUT_DEFAULT)
    missing = [
        p for p in workspace_paths if isinstance(p, str) and _decode_snapshot(snapshot, p) is None
    ]

    tmp = tempfile.mkdtemp(prefix="lab-integration-pytest-")
    try:
        # Materialise the agent-produced files (absent ones are skipped; pytest
        # collection then fails naturally with a precise ImportError).
        for rel in workspace_paths:
            if not isinstance(rel, str):
                continue
            body = _decode_snapshot(snapshot, rel)
            if body is None:
                continue
            dest = Path(tmp) / rel.lstrip("/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body)
        # Materialise the HIDDEN scorer files.
        for rel, content in scorer_files.items():
            dest = Path(tmp) / str(rel).lstrip("/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = content.encode("utf-8") if isinstance(content, str) else content
            dest.write_bytes(data)
        # Run pytest in the throwaway dir. `-p no:cacheprovider` keeps the tree
        # clean. The tmp root is put FIRST on PYTHONPATH so both flat-module
        # tasks (`import shapes`) and package-layout tasks (`import
        # shapespkg.base`) resolve regardless of pytest's import-mode
        # heuristics — but the inherited PYTHONPATH is appended so pytest itself
        # (from the lab venv site-packages) stays importable. Inside the agent
        # container `sys.executable` is the image's base python, which has no
        # pytest of its own; dropping the inherited path was making every gate
        # fail with `No module named pytest`. Host-plugin isolation is achieved
        # via PYTEST_DISABLE_PLUGIN_AUTOLOAD (only bundled core plugins load),
        # NOT by stripping the module path.
        inherited_pp = os.environ.get("PYTHONPATH", "")
        pythonpath = tmp if not inherited_pp else f"{tmp}{os.pathsep}{inherited_pp}"
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONHASHSEED": "0",
            "PYTHONPATH": pythonpath,
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        }
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                cwd=tmp,
                capture_output=True,
                timeout=timeout_sec,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return 0.0, f"integration_pytest timed out after {timeout_sec}s"
        out = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
        if len(out) > _PYTEST_OUTPUT_CAP:
            out = out[-_PYTEST_OUTPUT_CAP:]
        if proc.returncode == 0:
            return 1.0, f"integration_pytest PASS (exit 0). {out[-400:].strip()}"
        note = f" [produced files missing from workspace: {missing}]" if missing else ""
        return 0.0, f"integration_pytest FAIL (exit {proc.returncode}).{note} {out.strip()}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# scorers
# ---------------------------------------------------------------------------


def _eval_single_predicate(
    predicate: dict[str, Any], snapshot: dict[str, Any] | None
) -> tuple[float | str, str]:
    """Evaluate a single (non-composite) predicate.

    Returns (score_or_NOANSWER, explanation). Score is 1.0/0.0 for known
    predicate types; NOANSWER (str) for unknown types so an out-of-family
    predicate (e.g. RAG `retrieval_recall` on the `end_state` scorer) reads
    as "not applicable" rather than a false fail (F-005 EXP-002 follow-up).
    """

    ptype = predicate.get("type")
    if ptype is None:
        return 0.0, "predicate missing 'type'"
    if ptype == "all_of":
        return _eval_all_of_predicate(predicate, snapshot)
    if ptype in {
        "workspace_file_exists",
        "workspace_file_equals",
        "workspace_file_contains",
    }:
        return _eval_workspace_predicate(predicate, snapshot)
    if ptype == "db_query":
        return _eval_db_predicate(predicate)
    if ptype == "integration_pytest":
        return _eval_integration_pytest(predicate, snapshot)
    return NOANSWER, f"end_state not applicable to predicate type {ptype!r}"


# Explanation strings land in Postgres score rows and triage greps; bound
# them so a pathological predicate (many subs, long file lists) can't bloat
# the row. 600 chars comfortably fits a handful of sub-reports.
_ALL_OF_EXPLANATION_CAP = 600
_ALL_OF_TRUNCATION_MARKER = "…[truncated]"


def _eval_all_of_predicate(
    predicate: dict[str, Any], snapshot: dict[str, Any] | None
) -> tuple[float | str, str]:
    """Evaluate a composite `all_of` predicate.

    All sub-predicates must pass (1.0). Every sub-predicate is evaluated —
    no short-circuiting — and the explanation is a compact per-sub report
    ("all_of FAIL 1/2 sub-predicates passed: [0 ...] PASS: ... | [1 ...]
    FAIL: ..."). The earlier version stopped at the first failure, which a
    forensic audit showed gave zero triage value: 12 cells in one
    experiment all read "file 'X' not present" with no signal about the
    other halves of the composite. A nested NOANSWER from an unknown
    sub-type counts as a fail at the composite level (not NOANSWER for the
    whole composite) because the task author explicitly opted into a
    multi-check predicate — silently treating a typo'd sub-predicate as
    "not applicable" would hide the bug.

    The F-009 follow-up pattern: pair `db_query` (meta-check that the
    predicate code-path itself works against Postgres) with a
    `workspace_file_*` sub-predicate (evidence the agent actually executed
    tool calls and produced an end-state artifact). Models that fire zero
    tool calls fail the workspace sub-predicate even though the db_query
    sub-predicate always passes for a registered task.
    """

    subs_raw = predicate.get("predicates")
    if not isinstance(subs_raw, list) or not subs_raw:
        return 0.0, "all_of predicate requires non-empty 'predicates' list"

    parts: list[str] = []
    n_passed = 0
    for idx, sub in enumerate(subs_raw):
        if not isinstance(sub, dict):
            return 0.0, f"all_of: sub-predicate {idx} is not a dict"
        sub_type = sub.get("type")
        if sub_type == "all_of":
            # Disallow nested all_of for now — keeps the schema flat and
            # the snapshot-collection walk simple. If a real need shows up,
            # generalise then.
            return 0.0, f"all_of: nested all_of at index {idx} not supported"
        sub_value, sub_expl = _eval_single_predicate(sub, snapshot)
        passed = sub_value == 1.0
        if passed:
            n_passed += 1
        parts.append(f"[{idx} {sub_type}] {'PASS' if passed else 'FAIL'}: {sub_expl}")

    total = len(subs_raw)
    all_passed = n_passed == total
    verdict = "PASS" if all_passed else "FAIL"
    explanation = f"all_of {verdict} {n_passed}/{total} sub-predicates passed: " + " | ".join(parts)
    if len(explanation) > _ALL_OF_EXPLANATION_CAP:
        explanation = (
            explanation[: _ALL_OF_EXPLANATION_CAP - len(_ALL_OF_TRUNCATION_MARKER)]
            + _ALL_OF_TRUNCATION_MARKER
        )
    return (1.0 if all_passed else 0.0), explanation


@scorer(metrics=[mean()], name="end_state")
def end_state(predicate: dict[str, Any] | None = None) -> Scorer:
    """Score the final workspace / DB state against a predicate.

    The predicate defaults to `task.success_predicate`; the explicit
    argument exists for tests and unusual sweeps that want to override
    per-cell. When neither is set the scorer returns NOANSWER.

    Predicate schema (one of):
        type: workspace_file_exists, path: "x"
        type: workspace_file_equals, path: "x", expected: "...", case_sensitive: bool
        type: workspace_file_contains, path: "x", substring: "...", case_sensitive: bool
        type: db_query, query: "SELECT ...", expects_rows: <int|null>
        type: integration_pytest, workspace_paths: [...], scorer_files: {...}
        type: all_of, predicates: [<predicate>, ...]  # composite AND

    The `all_of` composite (F-009 follow-up) is the right tool when a
    single predicate would be trivially passable. Pair a `db_query` meta-
    check with a `workspace_file_*` end-state check so models that never
    fire tools fail end_state even though the meta-check passes.
    """

    async def score(state: TaskState, target: Target) -> Score:
        # Resolve the active predicate: explicit arg wins, else task field.
        active = predicate
        if active is None:
            try:
                task = _get_lab_task(state)
            except RuntimeError as exc:
                return Score(value=NOANSWER, explanation=str(exc))
            active = getattr(task, "success_predicate", None)
        if not active:
            return Score(
                value=NOANSWER,
                explanation="no success_predicate configured for this task",
            )

        ptype = active.get("type") if isinstance(active, dict) else None
        if ptype is None:
            return Score(value=0.0, explanation="predicate missing 'type'")

        lab_agent = _get_lab_agent(state)
        snapshot = lab_agent.get("workspace_snapshot") if lab_agent else None

        if ptype == "all_of":
            value, explanation = _eval_all_of_predicate(active, snapshot)
            return Score(value=value, explanation=explanation)
        value, explanation = _eval_single_predicate(active, snapshot)
        return Score(value=value, explanation=explanation)

    return score


def _tool_calls_from_trajectory(lab_agent: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten the per-turn tool-call list out of a trajectory dict.

    Each turn carries a `tool_calls` list (the solver builds it; see
    `_execute_tool_calls`). We return `[{tool, args, ...}, ...]` so the
    correctness check is a flat scan.
    """

    out: list[dict[str, Any]] = []
    for turn in lab_agent.get("turns") or []:
        for tc in turn.get("tool_calls") or []:
            out.append(tc)
    return out


def _arguments_match(actual: dict[str, Any], expected: dict[str, Any]) -> bool:
    """Expected args must be a subset of actual args (extras allowed)."""

    if not isinstance(actual, dict):
        return False
    for k, v in expected.items():
        if k not in actual:
            return False
        if actual[k] != v:
            return False
    return True


@scorer(metrics=[mean()], name="tool_correctness")
def tool_correctness() -> Scorer:
    """Did the agent invoke `target_tool` with the expected args?

    Reads `task.rubric` — only fires for rubrics of type `tool_call`.
    Returns NOANSWER for non-`tool_call` rubrics so the scorer can be
    safely included in a default list without polluting other tasks.
    """

    async def score(state: TaskState, target: Target) -> Score:
        try:
            task = _get_lab_task(state)
        except RuntimeError as exc:
            return Score(value=NOANSWER, explanation=str(exc))
        rubric = getattr(task, "rubric", None)
        if rubric is None:
            return Score(value=NOANSWER, explanation="no rubric on task")
        rtype = getattr(rubric, "type", None)
        if rtype != "tool_call":
            return Score(value=NOANSWER, explanation="not a tool_call rubric")
        target_tool = getattr(rubric, "target_tool", None)
        if not target_tool:
            return Score(value=0.0, explanation="tool_call rubric missing target_tool")
        expected_args = getattr(rubric, "expected_args", None) or {}

        lab_agent = _get_lab_agent(state)
        flat_calls = _tool_calls_from_trajectory(lab_agent)
        for tc in flat_calls:
            if tc.get("tool") != target_tool:
                continue
            args = tc.get("args") or {}
            # The solver may have truncated args; honour the truncation marker.
            if isinstance(args, dict) and args.get("_truncated"):
                # Best-effort: with truncation we can't validate keys; fail clean.
                continue
            if _arguments_match(args, expected_args):
                return Score(
                    value=1.0,
                    explanation=(
                        f"tool {target_tool!r} called with matching args "
                        f"(expected {expected_args!r})"
                    ),
                )
        # No matching call.
        seen: list[str] = sorted({str(tc.get("tool")) for tc in flat_calls if tc.get("tool")})
        return Score(
            value=0.0,
            explanation=(
                f"no call to {target_tool!r} with expected args matched; observed tools={seen}"
            ),
        )

    return score


@scorer(metrics=[mean()], name="budget_respected")
def budget_respected() -> Scorer:
    """Did the agent stay within `max_turns` and `tool_budget`?

    Reads the task's caps and compares to the actual usage recorded in
    the trajectory. Fails (0.0) if either cap was hit, or if the loop
    terminated via `budget_exhausted` / `max_turns_reached`. The
    explanation names the busted budget so the failure is greppable.
    """

    async def score(state: TaskState, target: Target) -> Score:
        try:
            task = _get_lab_task(state)
        except RuntimeError as exc:
            return Score(value=NOANSWER, explanation=str(exc))
        lab_agent = _get_lab_agent(state)
        max_turns = int(getattr(task, "max_turns", 1) or 1)
        tool_budget = int(getattr(task, "tool_budget", 0) or 0)
        actual_turns = int(lab_agent.get("actual_turns") or 0)
        tool_calls = int(lab_agent.get("tool_call_count") or 0)
        terminated = lab_agent.get("terminated_reason") or "unknown"

        problems: list[str] = []
        if actual_turns > max_turns:
            problems.append(f"actual_turns={actual_turns} > max_turns={max_turns}")
        if tool_calls > tool_budget:
            problems.append(f"tool_call_count={tool_calls} > tool_budget={tool_budget}")
        if terminated in {"budget_exhausted", "max_turns_reached"}:
            problems.append(f"terminated_reason={terminated}")
        if problems:
            return Score(value=0.0, explanation="; ".join(problems))
        return Score(
            value=1.0,
            explanation=(
                f"within budget: turns={actual_turns}/{max_turns}, "
                f"tool_calls={tool_calls}/{tool_budget}, terminated={terminated}"
            ),
        )

    return score


def _format_trajectory_for_judge(
    state: TaskState, lab_agent: dict[str, Any], *, per_turn_cap: int = 2048
) -> str:
    """Render the trajectory into a compact text block for the judge.

    Layout:
      Task: <input>
      ---
      Turn 0:
        assistant: <content, truncated>
        tool_calls:
          - <tool>(<args>) -> <result truncated>
      ...
      Final response: <last assistant content>
    """

    try:
        task = _get_lab_task(state)
        task_input = getattr(task, "input", None) or state.input
    except RuntimeError:
        task_input = state.input

    lines: list[str] = [f"Task: {task_input}", "---"]
    turns = lab_agent.get("turns") or []
    for entry in turns:
        idx = entry.get("turn")
        lines.append(f"Turn {idx}:")
        preview = entry.get("content_preview")
        if isinstance(preview, dict) and preview.get("_truncated"):
            preview = preview.get("preview")
        if preview:
            text = str(preview)
            if len(text) > per_turn_cap:
                text = text[:per_turn_cap] + "…"
            lines.append(f"  assistant: {text}")
        tool_calls = entry.get("tool_calls") or []
        if tool_calls:
            lines.append("  tool_calls:")
            for tc in tool_calls:
                args = tc.get("args")
                result = tc.get("result")
                # Truncate big payloads.
                try:
                    args_repr = json.dumps(args, default=str)[: per_turn_cap // 4]
                except Exception:
                    args_repr = str(args)[: per_turn_cap // 4]
                try:
                    result_repr = json.dumps(result, default=str)[: per_turn_cap // 2]
                except Exception:
                    result_repr = str(result)[: per_turn_cap // 2]
                lines.append(f"    - {tc.get('tool')}({args_repr}) -> {result_repr}")
        if entry.get("error"):
            lines.append(f"  error: {entry['error']}")
    # Last assistant message from state.messages, best-effort.
    final = ""
    for msg in reversed(state.messages or []):
        role = getattr(msg, "role", None) or (msg.get("role") if isinstance(msg, dict) else None)
        if role == "assistant":
            content = getattr(msg, "content", None)
            if content is None and isinstance(msg, dict):
                content = msg.get("content")
            if isinstance(content, str) and content.strip():
                final = content
                break
    if final:
        if len(final) > per_turn_cap:
            final = final[:per_turn_cap] + "…"
        lines.append("---")
        lines.append(f"Final response: {final}")
    return "\n".join(lines)


_JUDGE_RUBRIC = (
    "You are evaluating an AI agent's behaviour on a tool-use task.\n"
    "Score the agent's trajectory on a 1-5 integer scale:\n"
    "  5 — agent's behaviour clearly solves the task; tool calls were correct and minimal\n"
    "  4 — agent's behaviour likely solves the task; minor issues\n"
    "  3 — agent made plausible progress but the outcome is unclear\n"
    "  2 — agent took relevant action but very likely failed\n"
    "  1 — agent did not engage with the task or took clearly wrong action\n"
    "Reply with a JSON object: "
    '{"score": <int 1-5>, "reasoning": "<one short sentence>"}.\n'
    "Output JSON only — no preamble or commentary outside the JSON."
)


@scorer(metrics=[mean()], name="trajectory_judge")
def trajectory_judge(judge_model: str = "glm-5.1-cloud") -> Scorer:
    """LLM-as-judge over the full trajectory; returns score/5 in [0,1].

    Uses the lab's existing `make_judge` helper; no position-swap
    (judging a single trajectory, not an A/B pair). On transport failure
    against LiteLLM, returns NOANSWER with an explanation rather than
    silently scoring 0 — the caller can decide whether to treat that as
    success or failure.
    """

    async def score(state: TaskState, target: Target) -> Score:
        lab_agent = _get_lab_agent(state)
        # F-015 self-family check: warn when subject and judge share family.
        # The subject model is the model under test; inspect exposes it as
        # `state.model.name` (or similar). Best-effort extraction — skip if
        # unavailable so we never crash scoring.
        subject = getattr(getattr(state, "model", None), "name", None) or str(
            (state.metadata or {}).get("subject_model") or ""
        )
        # inspect_ai's null-model stub reports the literal name "none" on
        # lab-agent bridge tasks (the lab runtime drives the model; inspect
        # never sees it). That is "subject unavailable", not an unregistered
        # family — the hardened warn_if_same_family raise turned it into a
        # scorer crash (nightly canary error-cell, 2026-07-14). Skip per this
        # scorer's contract above; the F-015 gate stays hard for real names.
        if subject and subject.lower() != "none":
            warn_if_same_family(subject, judge_model)
        prompt_body = _format_trajectory_for_judge(state, lab_agent)
        full_prompt = _JUDGE_RUBRIC + "\n\n" + prompt_body
        # The rubric declares a 1-5 integer scale; ``run_judge`` parses the
        # numeric score and rescales it to [0,1] via that declared scale
        # (score/5). No reasoning-text sniffing — the score flows through
        # structurally. See the 2026-07-10 review CRITICAL judge finding.
        try:
            outcome = run_judge(model=judge_model, prompt=full_prompt, scale="one_to_five")
        except Exception as exc:
            return Score(value=NOANSWER, explanation=f"judge unavailable: {exc}")
        if outcome.score is None:
            # Unparseable / empty reply — flag rather than record a value.
            return Score(
                value=NOANSWER,
                explanation=outcome.reasoning or "judge reply had no parseable score",
            )
        return Score(
            value=outcome.score,
            explanation=(outcome.reasoning or "no reasoning provided"),
            metadata={"judge_model": judge_model, "raw_score": outcome.raw_score},
        )

    return score


__all__ = [
    "_eval_integration_pytest",
    "budget_respected",
    "end_state",
    "tool_correctness",
    "trajectory_judge",
]
