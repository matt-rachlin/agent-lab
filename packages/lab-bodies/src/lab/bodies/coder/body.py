"""Coder body — proposes (but does not apply) a unified diff for a task.

Tools (all ``side_effect="read"``):

- ``fs_grep(pattern, path_glob=None, max_results=20)`` — ripgrep wrapper.
- ``fs_read(path, start_line=1, end_line=120)`` — line-numbered file slice.
- ``git_diff(base_ref="HEAD")`` — current working-tree diff against ``base_ref``.
- ``repo_map_query(query, limit=10)`` — symbol lookup via
  :func:`lab.platform.repo_map.search_symbols`.
- ``propose_patch(file, old_text, new_text)`` — returns a unified-diff
  fragment. Does NOT write to disk.

The body returns ``{patch, files_touched, explanation, tool_results}``. The
patch is the concatenation of every ``propose_patch`` call's unified diff —
the caller can apply it (or score the agent's choice and discard it).
"""

from __future__ import annotations

import difflib
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, Tool, run_agent
from lab.platform.composition import Verdict, VerifierBackend
from lab.platform.repo_map import build_repo_map, search_symbols

#: ADR-014 §5 pipeline: the coder emits a patch, then a ``verifier_stage``
#: runs test-execution over it (ADR-042 test-grounded path). The body runs
#: :func:`assert_verifier_wired` over this list at entry.
_PIPELINE_STAGES = ["coder", VERIFIER_STAGE]


class TestRunner(Protocol):
    """Applies ``patch`` to a copy of ``repo_root`` and runs its tests.

    Same shape as :class:`lab.bodies.agentless.TestRunner`. The coder body
    proposes a patch but has no gold tests of its own, so correctness
    verification requires the CALLER to supply the test harness (e.g. the
    EXP-067 SWE-bench runner). Without one, the ``verifier_stage`` falls back
    to a ``git apply --check`` grounding check — necessary, not sufficient.
    """

    def __call__(self, *, repo_root: str, patch: str) -> tuple[bool, str]:
        """Return ``(tests_passed, summary)``."""
        ...


_SYSTEM = """You are a coding agent. The user describes a coding task; you \
inspect the repo and PROPOSE a patch as a unified diff. You DO NOT apply \
the patch — the caller will.

Your tools:
- `fs_grep(pattern, path_glob=None, max_results=20)` — ripgrep. Locate \
symbols, references, or strings.
- `fs_read(path, start_line=1, end_line=120)` — line-numbered file slice. \
Always read a tight window; never re-read whole 1000-line files.
- `git_diff(base_ref="HEAD")` — current working-tree diff. Use to check \
what has already changed.
- `repo_map_query(query, limit=10)` — fuzzy symbol lookup across the repo. \
Returns {name, kind, file, line} hits.
- `propose_patch(file, old_text, new_text)` — turn an edit into a unified \
diff fragment. Returns `{file, diff}`. NEVER applies it.

Method:
1. Use fs_grep + repo_map_query to find the file(s) the task targets.
2. fs_read the relevant region (tight line range).
3. Decide the minimal edit. Call propose_patch(file, old_text, new_text) — \
`old_text` must be a contiguous chunk of the file (verbatim) and \
`new_text` is what to replace it with.
4. When the patch is complete, write a short final assistant message \
summarizing what you changed and WHY. Do NOT apply the patch.

Hard rules:
- NEVER claim "applied" or "wrote the file" — you cannot.
- Keep `old_text` short and specific to avoid ambiguous matches.
- One propose_patch call per atomic edit; you may make several across \
multiple files.
- If the task is impossible from the repo state, say so plainly and call \
no propose_patch."""


@dataclass
class CoderResult:
    """Output of :func:`code`.

    ``patch`` is the concatenated unified diff. ``files_touched`` lists
    distinct ``file`` arguments of every ``propose_patch`` call (insertion
    order). ``explanation`` is the agent's final assistant message.
    """

    patch: str
    files_touched: list[str] = field(default_factory=list)
    explanation: str = ""
    tool_results: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: int = 0
    stop: str = ""
    #: Verdict of the downstream ``verifier_stage`` (ADR-014 §5). ``valid`` is
    #: True only when a caller-supplied ``test_runner`` reports passing tests;
    #: without one the patch is apply-checked but stays UNVERIFIED (see
    #: :func:`_coder_verifier_backend`).
    verifier_verdict: Verdict | None = None


def _resolve_in_root(root: Path, rel: str) -> Path:
    """Resolve ``rel`` against ``root`` and refuse paths that escape.

    Same posture as codebase_qa: ``rel`` is from the LLM, so absolute paths
    and ``..`` segments are both rejected unless they stay inside root.
    """
    candidate = (root / rel).resolve() if not Path(rel).is_absolute() else Path(rel).resolve()
    root_resolved = root.resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"path {rel!r} resolves outside root {root_resolved}") from exc
    return candidate


def _fs_grep_impl(*, root: Path) -> Callable[..., dict[str, Any]]:
    rg = shutil.which("rg")

    def impl(pattern: str, path_glob: str | None = None, max_results: int = 20) -> dict[str, Any]:
        max_results = max(1, min(int(max_results), 200))
        target = root
        if path_glob:
            try:
                target = _resolve_in_root(root, path_glob)
            except ValueError as exc:
                return {"error": str(exc), "matches": []}
        if rg:
            cmd = [
                rg,
                "--no-heading",
                "--line-number",
                "--max-count",
                str(max_results),
                "--with-filename",
                "-S",
                pattern,
                str(target),
            ]
        else:
            cmd = ["grep", "-rn", "--include=*", "-m", str(max_results), pattern, str(target)]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"error": f"grep failed: {exc}", "matches": []}
        matches: list[dict[str, Any]] = []
        for line in (res.stdout or "").splitlines()[:max_results]:
            parts = line.split(":", 2)
            if len(parts) < 3:
                continue
            file_path, line_no, text = parts
            try:
                rel = str(Path(file_path).resolve().relative_to(root.resolve()))
            except ValueError:
                rel = file_path
            try:
                line_int = int(line_no)
            except ValueError:
                continue
            matches.append({"file": rel, "line": line_int, "text": text.rstrip()[:300]})
        return {"matches": matches, "count": len(matches)}

    return impl


def _fs_read_impl(*, root: Path) -> Callable[..., dict[str, Any]]:
    def impl(path: str, start_line: int = 1, end_line: int = 120) -> dict[str, Any]:
        try:
            resolved = _resolve_in_root(root, path)
        except ValueError as exc:
            return {"error": str(exc)}
        if not resolved.is_file():
            return {"error": f"{path!r} is not a file"}
        start_line = max(1, int(start_line))
        end_line = max(start_line, min(int(end_line), start_line + 800))
        try:
            text = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return {"error": f"read failed: {exc}"}
        lines = text.splitlines()
        slice_ = lines[start_line - 1 : end_line]
        numbered = "\n".join(f"{start_line + i}: {ln}" for i, ln in enumerate(slice_))
        return {
            "path": str(resolved.relative_to(root.resolve())),
            "start_line": start_line,
            "end_line": min(end_line, len(lines)),
            "total_lines": len(lines),
            "text": numbered,
        }

    return impl


def _git_diff_impl(*, root: Path) -> Callable[..., dict[str, Any]]:
    git = shutil.which("git")

    def impl(base_ref: str = "HEAD") -> dict[str, Any]:
        if not git:
            return {"error": "git not found on PATH", "diff": ""}
        if not isinstance(base_ref, str) or not base_ref or base_ref.startswith("-"):
            return {"error": f"invalid base_ref {base_ref!r}", "diff": ""}
        try:
            res = subprocess.run(
                [git, "-C", str(root), "diff", base_ref, "--no-color"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"error": f"git diff failed: {exc}", "diff": ""}
        diff = res.stdout or ""
        # Cap to avoid eating context on huge diffs.
        if len(diff) > 8000:
            diff = diff[:8000] + "\n... [truncated]"
        return {"diff": diff, "base_ref": base_ref}

    return impl


def _repo_map_query_impl(*, root: Path) -> Callable[..., dict[str, Any]]:
    # Build once per body run; symbol lookups are cheap thereafter.
    _cache: dict[str, Any] = {}

    def impl(query: str, limit: int = 10) -> dict[str, Any]:
        limit = max(1, min(int(limit), 50))
        rm = _cache.get("repo_map")
        if rm is None:
            rm = build_repo_map(root, include_globs=["*.py"])
            _cache["repo_map"] = rm
        hits = search_symbols(rm, query, limit=limit)
        return {
            "hits": [
                {"name": h.name, "kind": h.kind, "file": h.file, "line": h.line} for h in hits
            ],
            "count": len(hits),
        }

    return impl


def _propose_patch_impl(
    *,
    root: Path,
    files_touched: list[str],
    patches: list[str],
) -> Callable[..., dict[str, Any]]:
    def impl(file: str, old_text: str, new_text: str) -> dict[str, Any]:
        try:
            resolved = _resolve_in_root(root, file)
        except ValueError as exc:
            return {"error": str(exc)}
        rel = str(resolved.relative_to(root.resolve())) if resolved.exists() else file
        if not isinstance(old_text, str) or not isinstance(new_text, str):
            return {"error": "old_text and new_text must be strings"}
        if resolved.exists():
            try:
                current = resolved.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return {"error": f"read failed: {exc}"}
            if old_text and old_text not in current:
                return {"error": f"old_text not found in {rel!r}"}
            updated = current.replace(old_text, new_text, 1) if old_text else current + new_text
            before = current
        else:
            # New file path — old_text must be empty.
            if old_text:
                return {"error": f"file {rel!r} does not exist; old_text must be empty"}
            before = ""
            updated = new_text
        diff = "".join(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
                n=3,
            )
        )
        if not diff:
            return {"error": "no-op edit (old_text == new_text)", "file": rel, "diff": ""}
        if rel not in files_touched:
            files_touched.append(rel)
        patches.append(diff)
        return {"file": rel, "diff": diff}

    return impl


def _final_answer(res: AgentResult) -> str:
    for msg in reversed(res.messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    for msg in reversed(res.messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def _build_tools(
    *,
    root: Path,
    files_touched: list[str],
    patches: list[str],
) -> list[Tool]:
    return [
        Tool(
            name="fs_grep",
            description=(
                "Regex search across files under the repo root. Returns {file, line, text} matches."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "path_glob": {"type": "string"},
                    "max_results": {"type": "integer", "minimum": 1, "maximum": 200},
                },
                "required": ["pattern"],
            },
            impl=_fs_grep_impl(root=root),
            side_effect="read",
        ),
        Tool(
            name="fs_read",
            description=(
                "Read a line-numbered slice of a file. Pass a tight [start_line, end_line] window."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer", "minimum": 1},
                    "end_line": {"type": "integer", "minimum": 1},
                },
                "required": ["path"],
            },
            impl=_fs_read_impl(root=root),
            side_effect="read",
        ),
        Tool(
            name="git_diff",
            description=(
                "Working-tree diff against base_ref (default HEAD). "
                "Read-only — no commits, no staging."
            ),
            parameters={
                "type": "object",
                "properties": {"base_ref": {"type": "string"}},
            },
            impl=_git_diff_impl(root=root),
            side_effect="read",
        ),
        Tool(
            name="repo_map_query",
            description=(
                "Symbol lookup across the repo. Returns {name, kind, file, "
                "line} hits ranked exact → substring → fuzzy."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                },
                "required": ["query"],
            },
            impl=_repo_map_query_impl(root=root),
            side_effect="read",
        ),
        Tool(
            name="propose_patch",
            description=(
                "Express an edit as a unified-diff fragment. `old_text` "
                "must appear verbatim in the file (or be empty for a new "
                "file). NEVER applies the patch."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "file": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                "required": ["file", "old_text", "new_text"],
            },
            impl=_propose_patch_impl(root=root, files_touched=files_touched, patches=patches),
            side_effect="read",
        ),
    ]


# ---------------------------------------------------------------------------
# verifier_stage backend (ADR-042 test-grounded path)
# ---------------------------------------------------------------------------

# Strict-then-lenient ``git apply --check`` — mirrors
# lab.bodies.agentless._APPLY_STRATEGIES. A correct edit can still produce a
# malformed unified diff (wrong hunk counts); the lenient pass recounts.
_APPLY_CHECK_STRATEGIES: tuple[tuple[str, ...], ...] = (
    ("git", "apply", "--check", "-"),
    ("git", "apply", "--check", "--recount", "-C1", "-"),
)


def _patch_applies(*, root: Path, patch: str) -> tuple[bool, str]:
    """Dry-run ``git apply --check`` (strict then lenient). Side-effect-free —
    never mutates ``root``. Returns ``(applies, error_message)``."""

    if not patch.strip():
        return False, "empty patch"
    git = shutil.which("git")
    if not git:
        return False, "git not found on PATH"
    last_err = "git apply --check refused the patch"
    for argv in _APPLY_CHECK_STRATEGIES:
        try:
            proc = subprocess.run(
                [git, *argv[1:]],
                input=patch.encode("utf-8"),
                cwd=str(root),
                capture_output=True,
                timeout=15,
                check=False,
            )
        except (FileNotFoundError, subprocess.SubprocessError, OSError) as exc:
            return False, f"git apply check failed to run: {exc}"
        if proc.returncode == 0:
            return True, ""
        last_err = proc.stderr.decode("utf-8", errors="replace").strip() or last_err
    return False, last_err[:400]


def _coder_verifier_backend(*, root: Path, test_runner: TestRunner | None) -> VerifierBackend:
    """Backend for the ``verifier_stage`` over the emitted patch (``claim``).

    Trust ceiling is honest and load-bearing here (Codex review): the coder
    PROPOSES a patch but owns no gold tests, so it cannot self-verify
    correctness. Two rungs:

    - ``test_runner`` supplied → run it → ``valid=tests_passed``. This is the
      correctness verifier (EXP-067 ``run_tests=True`` path); the caller owns
      the gold tests.
    - No ``test_runner`` → ``git apply --check`` grounding only. A clean apply
      is necessary-not-sufficient for correctness, so the verdict stays
      ``valid=False`` (UNVERIFIED) with the apply outcome in the reason. The
      body never fabricates a verified verdict it cannot ground.

    TODO(EXP-067): thread the SWE-bench gold-test harness
    (``lab.eval`` external ``swe_bench`` / ``grade_patch``) in as the default
    ``test_runner`` so coder reaches verified trust on graded instances.
    """

    def backend(claim: str, _context: str) -> Verdict:
        patch = claim
        if not patch.strip():
            return Verdict(valid=False, reason="no patch proposed; nothing to verify")
        if test_runner is not None:
            passed, summary = test_runner(repo_root=str(root), patch=patch)
            prefix = "tests passed" if passed else "tests failed"
            return Verdict(valid=passed, reason=f"{prefix}: {summary}".rstrip(": "))
        applies, err = _patch_applies(root=root, patch=patch)
        if applies:
            return Verdict(
                valid=False,
                reason=(
                    "patch applies cleanly (git apply --check) but correctness is "
                    "UNVERIFIED: supply a test_runner (EXP-067 gold-tests path) to "
                    "reach verified trust"
                ),
            )
        return Verdict(valid=False, reason=f"patch does not apply: {err}")

    return backend


def code(
    *,
    task: str,
    repo_root: str,
    model: str = "qwen3-coder-30b",
    max_tool_calls: int = 16,
    timeout: int = 120,
    num_ctx: int | None = None,
    test_runner: TestRunner | None = None,
    litellm_key: str | None = None,
) -> dict[str, Any]:
    """Run the coder body against ``repo_root`` for the given coding ``task``.

    Returns ``{patch, files_touched, explanation, tool_results, tool_calls,
    stop}``. The patch is the concatenation of every successful
    ``propose_patch`` call's unified diff fragment. It is the caller's
    responsibility to apply (or score) the patch.

    Read-only: the body is wired with ``allow_side_effects={"read"}`` so
    even an external_read tool would be refused if one were added.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    root_path = Path(repo_root).expanduser().resolve()
    if not root_path.is_dir():
        raise ValueError(f"repo_root {root_path} is not a directory")

    # Compose-time gate (ADR-014 §5): fail fast unless a verifier_stage runs
    # after this REQUIRED body.
    assert_verifier_wired(body_name="coder", stages=_PIPELINE_STAGES)

    files_touched: list[str] = []
    patches: list[str] = []
    tools = _build_tools(root=root_path, files_touched=files_touched, patches=patches)

    res = run_agent(
        settings=settings,
        litellm_key=key,
        model=model,
        system=_SYSTEM,
        user=(
            f"Repo root: {root_path}\n\n"
            f"Task:\n{task}\n\n"
            "Inspect the repo, then call propose_patch for the edit. "
            "Finish with a short explanation of what you changed and why."
        ),
        tools=tools,
        actor="coder",
        allow_side_effects=frozenset({"read"}),
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
        num_ctx=num_ctx,
    )
    patch = "".join(patches)
    # verifier_stage (ADR-042): the emitted patch is the claim; test-execution
    # (or, absent a test_runner, a git-apply grounding check) is the verifier.
    verdict = verify_emission(
        backend=_coder_verifier_backend(root=root_path, test_runner=test_runner),
        claim=patch,
        context=task,
    )
    return {
        "patch": patch,
        "files_touched": list(dict.fromkeys(files_touched)),
        "explanation": _final_answer(res),
        "tool_results": res.tool_results,
        "tool_calls": res.tool_calls,
        "stop": res.stop_reason,
        "verifier_verdict": verdict,
    }


__all__ = ["CoderResult", "TestRunner", "code"]
