"""Agentless body — localize -> repair -> validate, the SWE-bench baseline.

Three distinct LLM passes (per Xia et al. 2024):

1. ``_localize``: build the repo map (PageRank optional) and ask the LLM to
   name the file(s) and function(s) that need to change.
2. ``_repair``: feed the localized signatures + issue text into the LLM and
   ask for a single unified diff. Retried up to ``max_repair_attempts``
   times if the diff doesn't apply cleanly.
3. ``_validate``: when ``run_tests=True``, apply the diff inside a sandboxed
   workspace via :class:`TestRunner` and parse pass/fail.

The default :class:`TestRunner` shells out to the lab's podman sandbox via
:class:`lab.agent.sandbox.Sandbox`. Tests inject a mock runner; the body's
own unit tests never touch podman.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel, ConfigDict, Field

from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.core.settings import Settings, get_settings
from lab.platform.agent_runtime import AgentResult, run_agent
from lab.platform.composition import Verdict, VerifierBackend

if TYPE_CHECKING:
    # ADR-017 DAG: lab-eval sits ABOVE lab-bodies (ARCH-1). `Judge` is a
    # type-annotation-only symbol; import it under TYPE_CHECKING to avoid a
    # forbidden upward runtime edge (import-linter: exclude_type_checking_imports).
    from lab.eval.framework import Judge
from lab.platform.repo_map import build_repo_map, signature_headers

_DEFAULT_MODEL = "devstral-24b"

#: ADR-014 §5 pipeline: localize → repair emit a patch, then a
#: ``verifier_stage`` runs test-execution over it (ADR-042 "test-grounded"
#: path; EXP-067 ``run_tests=True``). The body runs
#: :func:`assert_verifier_wired` over this list at entry.
_PIPELINE_STAGES = ["agentless", VERIFIER_STAGE]

_LOCALIZE_SYSTEM = """You are the LOCALIZE phase of an Agentless coding \
pipeline. You see an issue description plus a compact summary of the \
repository (top files ranked by PageRank, with their top-level signatures). \
Your job: pick the file(s) and top-level function(s)/class(es) that need to \
change.

Return EXACTLY one JSON object as your entire response:

{"files": ["path/to/a.py", "path/to/b.py"],
 "functions": ["module.fn", "module.Class.method"],
 "reasoning": "<one or two sentence justification>"}

Rules:
- Prefer ONE file when one is enough. Maximum 3 files.
- Function names use dotted form (file.function) so the repair phase can \
locate them.
- If the issue is too vague to localize, return empty lists and explain why."""

_REPAIR_SYSTEM = """You are the REPAIR phase of an Agentless coding \
pipeline. You see the issue text, the localized file signatures, and the \
files chosen by the localize phase. Produce a SINGLE unified diff that \
fixes the issue.

Hard rules:
- Output ONLY the unified diff. No prose, no fences, no commentary.
- Use canonical headers: `--- a/<path>` and `+++ b/<path>`.
- Paths are repo-root-relative (no leading slash).
- Keep edits minimal — the smaller the diff, the higher the apply rate.
- Do not invent files."""

_JSON_OBJ_RE = re.compile(r"\{[\s\S]*\}")
_DIFF_FENCE_RE = re.compile(r"^```(?:diff|patch)?\s*\n([\s\S]*?)\n```\s*$", re.MULTILINE)

# Anchors extracted from the issue text. Dotted form (lab.foo.bar.baz) and
# slash form (packages/lab-foo/src/...) are both surfaced — SWE-bench-style
# issues routinely name the fix-site module that way, and EXP-041 smoke
# showed the LLM correctly refuses to localize when the named file/module
# isn't visible in the top-files block.
_DOTTED_PATH_RE = re.compile(r"\b([a-zA-Z_][\w]*(?:\.[a-zA-Z_][\w]*){1,})\b")
_SLASH_PATH_RE = re.compile(r"\b((?:[\w.-]+/){1,}[\w.-]+\.py)\b|\b((?:[\w.-]+/){2,}[\w.-]+)\b")


class TestRunner(Protocol):
    """Runs the test suite of a repo+patch and reports pass/fail.

    Implementations are responsible for applying ``patch`` to a copy of
    ``repo_root`` and executing the project's test command. The default
    implementation uses the podman sandbox; tests substitute an in-process
    mock so unit tests never invoke podman.
    """

    def __call__(self, *, repo_root: str, patch: str) -> tuple[bool, str]:
        """Return ``(tests_passed, summary)``. ``summary`` is short prose
        explaining the result (one line of pytest output, an error string,
        etc.). ``tests_passed=False`` covers both failed tests and any
        runner-level error (patch did not apply, runner crashed, etc.)."""
        ...


class AgentlessConfig(BaseModel):
    """Configuration for an :func:`agentless` run."""

    model_config = ConfigDict(frozen=True)

    max_localize_tokens: int = Field(default=8000, ge=512)
    max_repair_attempts: int = Field(default=3, ge=1, le=10)
    run_tests: bool = True
    use_pagerank: bool = True
    model: str = _DEFAULT_MODEL
    timeout: int = Field(default=120, ge=10)
    # Cap on top-files surfaced to the localize prompt. PageRank-weighted
    # when use_pagerank=True; otherwise insertion order.
    localize_top_files: int = Field(default=20, ge=1, le=200)


class AgentlessResult(BaseModel):
    """Output of :func:`agentless`."""

    model_config = ConfigDict(frozen=True)

    localized_files: list[str] = Field(default_factory=list)
    localized_functions: list[str] = Field(default_factory=list)
    patches_tried: list[str] = Field(default_factory=list)
    chosen_patch: str | None = None
    tests_passed: bool | None = None
    reason: str = ""
    #: Verdict of the downstream ``verifier_stage`` (ADR-014 §5). ``valid`` is
    #: True iff test-execution (the ``_validate`` phase, ``run_tests=True``)
    #: passed on the chosen patch. ``run_tests=False`` or no applicable patch
    #: → ``valid=False``: an unvalidated patch cannot reach verified trust.
    verifier_verdict: Verdict | None = None


def _final_assistant(res: AgentResult) -> str:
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


def _parse_localize_json(raw: str) -> tuple[list[str], list[str], str]:
    """Best-effort parse of the LOCALIZE phase's JSON response.

    Returns ``(files, functions, reasoning)``. On parse failure the lists
    are empty and ``reasoning`` carries the raw response so the caller can
    surface it through ``AgentlessResult.reason``.
    """
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    match = _JSON_OBJ_RE.search(text)
    if match:
        candidates.append(match.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        files = obj.get("files")
        functions = obj.get("functions")
        reasoning = obj.get("reasoning")
        if not isinstance(files, list):
            files = []
        if not isinstance(functions, list):
            functions = []
        return (
            [str(f) for f in files if isinstance(f, str)],
            [str(fn) for fn in functions if isinstance(fn, str)],
            str(reasoning or "").strip(),
        )
    return [], [], raw.strip()[:500]


def _strip_diff_fence(raw: str) -> str:
    """Pull a unified diff out of a possibly-fenced LLM response."""
    text = raw.strip()
    fence_match = _DIFF_FENCE_RE.search(text)
    if fence_match:
        return fence_match.group(1).strip() + "\n"
    if text.startswith("```"):
        text = re.sub(r"^```(?:diff|patch)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip() + "\n" if text.strip() else ""


def _issue_path_hints(issue: str) -> tuple[set[str], set[str]]:
    """Pull module/file anchors out of an issue body.

    Returns ``(dotted_modules, slash_paths)`` — the two shapes SWE-bench-
    style issues use to name a fix site. EXP-041 smoke (commit cf27866)
    showed 6/12 agentless cells short-circuiting because the issue named
    a module (e.g. ``lab.rag.rerank``, ``lab.bodies.verifier.verifier``)
    that wasn't in the top-20 PageRank slice. Force-including the anchor
    files in the prompt is the load-bearing fix; this helper extracts the
    anchors, :func:`_anchor_paths_for_hints` resolves them to repo paths.
    """
    if not issue:
        return set(), set()
    dotted: set[str] = set()
    for match in _DOTTED_PATH_RE.finditer(issue):
        token = match.group(1)
        # Filter out tokens that look like file extensions or non-module
        # noise: must have at least one alpha-leading segment and no
        # trailing extension like ``.py`` (those land in slash_paths).
        if token.endswith((".py", ".md", ".yaml")):
            continue
        dotted.add(token)
    slashes: set[str] = set()
    for match in _SLASH_PATH_RE.finditer(issue):
        token = match.group(1) or match.group(2)
        if token:
            slashes.add(token.rstrip("/"))
    return dotted, slashes


def _anchor_paths_for_hints(
    *,
    all_files: list[str],
    dotted: set[str],
    slashes: set[str],
) -> list[str]:
    """Match issue-derived anchors against the repo file list.

    For each dotted-module anchor (``lab.bodies.verifier.verifier``) we
    convert to a path fragment (``lab/bodies/verifier/verifier``) and pick
    every file whose path contains it. For each slash anchor we do
    substring containment. Result is the de-duplicated, sort-stable list
    of anchored paths so prompt construction stays deterministic.
    """
    matched: list[str] = []
    seen: set[str] = set()
    fragments: list[str] = []
    for d in dotted:
        # Skip single-segment tokens — those collide with bare names.
        if "." not in d:
            continue
        fragments.append(d.replace(".", "/"))
    for s in slashes:
        # Normalize: strip leading "./" if present.
        fragments.append(s.lstrip("./"))
    for path in all_files:
        for frag in fragments:
            if not frag:
                continue
            # Substring match — catches both ``lab/rag/rerank`` (matches
            # ``packages/lab-rag/src/lab/rag/rerank.py`` AND any rerank/*.py)
            # and explicit relpath fragments.
            if frag and frag in path:
                if path not in seen:
                    seen.add(path)
                    matched.append(path)
                break
    return matched


def _build_localize_user(
    *,
    repo_root: Path,
    issue: str,
    config: AgentlessConfig,
) -> str:
    """Build the LOCALIZE phase user prompt — top files + signatures.

    Files are ranked by PageRank when ``config.use_pagerank=True``; otherwise
    insertion order. We cap the prompt budget at ``max_localize_tokens``
    characters as a coarse proxy (a real tokenizer would be heavier and the
    cap exists purely to keep latency bounded).

    EXP-041 smoke (commit cf27866) showed PageRank-only selection floors
    the body at ~50% empty-localize on swe-bench-mini: niche modules
    (rerank, verifier.verifier, bodies/coder) rank below the top-20 cap
    and the model correctly refuses when its candidate list is empty.
    The fix: parse module/path anchors out of the issue and pin those
    files into the prompt before the PageRank tail, so the model always
    sees its named target.
    """
    rmap = build_repo_map(
        repo_root,
        include_globs=["*.py"],
        use_pagerank=config.use_pagerank,
    )
    by_weight = sorted(rmap.files, key=lambda fe: -fe.weight)
    weight_top = by_weight[: config.localize_top_files]
    dotted, slashes = _issue_path_hints(issue)
    anchored_paths = _anchor_paths_for_hints(
        all_files=[fe.path for fe in rmap.files],
        dotted=dotted,
        slashes=slashes,
    )
    # Anchored files go FIRST so the LLM sees its named target. Cap the
    # anchored block so a pathological issue with hundreds of hints can't
    # eat the whole context — generous (50) because real SWE-bench issues
    # cite at most a handful of paths.
    anchor_cap = min(50, max(config.localize_top_files * 2, 20))
    anchored_paths = anchored_paths[:anchor_cap]
    by_path = {fe.path: fe for fe in rmap.files}
    final_paths: list[str] = []
    seen: set[str] = set()
    for path in anchored_paths:
        if path in by_path and path not in seen:
            seen.add(path)
            final_paths.append(path)
    for fe in weight_top:
        if fe.path not in seen:
            seen.add(fe.path)
            final_paths.append(fe.path)
    final_entries = [by_path[p] for p in final_paths]
    sig_index = signature_headers(rmap, files=final_paths, max_lines=20)
    lines: list[str] = [f"Issue:\n{issue.strip()}\n"]
    if anchored_paths:
        lines.append("Files matching anchors mentioned in the issue (always shown first):")
    else:
        lines.append("Top files by PageRank weight (highest first):")
    pagerank_header_shown = not anchored_paths
    for fe in final_entries:
        if not pagerank_header_shown and fe.path not in anchored_paths:
            lines.append("\nTop files by PageRank weight (highest first):")
            pagerank_header_shown = True
        lines.append(f"\n## {fe.path}  (weight={fe.weight:.3f}, lines={fe.lines})")
        sigs = sig_index.get(fe.path)
        if sigs:
            lines.append("```python")
            lines.extend(sigs)
            lines.append("```")
        if sum(len(s) for s in lines) > config.max_localize_tokens:
            lines.append("... [truncated]")
            break
    lines.append("\nReturn the JSON object naming the fix-site files + functions, as instructed.")
    return "\n".join(lines)


def _build_repair_user(
    *,
    repo_root: Path,
    issue: str,
    files: Iterable[str],
    functions: Iterable[str],
    prior_failures: list[str],
) -> str:
    """Build the REPAIR phase user prompt — issue + localized signatures.

    Prior attempts that failed to apply are summarized so the model has a
    chance to vary its approach. We include the full content of localized
    files (capped per-file) so the model can produce accurate context lines.
    """
    parts: list[str] = [f"Issue:\n{issue.strip()}\n"]
    parts.append("Localized files:")
    for path in files:
        full_path = repo_root / path
        if not full_path.is_file():
            parts.append(f"\n## {path}  (NOT FOUND)")
            continue
        try:
            text = full_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            parts.append(f"\n## {path}  (read failed: {exc})")
            continue
        # Cap each file's body so a giant module doesn't blow context.
        if len(text) > 4000:
            text = text[:4000] + "\n# ... [truncated]\n"
        parts.append(f"\n## {path}\n```python\n{text}```")
    if functions:
        parts.append("\nLocalized functions: " + ", ".join(functions))
    if prior_failures:
        parts.append(
            "\nPrior repair attempts failed to apply:\n"
            + "\n".join(f"  attempt {i + 1}: {reason}" for i, reason in enumerate(prior_failures))
            + "\nProduce a different diff this time."
        )
    parts.append("\nOutput the unified diff only.")
    return "\n".join(parts)


def _llm_call(
    *,
    settings: Settings,
    litellm_key: str,
    system: str,
    user: str,
    actor: str,
    model: str,
    timeout: int,
) -> AgentResult:
    """Toolless single-turn LLM call via :func:`run_agent`.

    Agentless phases don't need tool use — each phase is a fresh, isolated
    completion. Using ``run_agent`` keeps audit logging consistent with the
    other bodies (every call records under ``actor`` for ADR-013 audit) and
    inherits cache_control wiring for prefix reuse.
    """
    return run_agent(
        settings=settings,
        litellm_key=litellm_key,
        model=model,
        system=system,
        user=user,
        tools=[],
        actor=actor,
        max_turns=1,
        max_tool_calls=1,
        timeout=timeout,
    )


# Progressive ``git apply`` strategies, strict first. LLMs reliably produce
# the CORRECT edit but a MALFORMED unified diff — wrong hunk line counts
# (``@@ -a,N +c,M @@``) and dropped/altered context lines. A strict
# ``git apply`` rejects these as "corrupt patch" even when the fix is right
# (EXP-066c: devstral's is_even fix was correct but every attempt failed the
# strict check). ``--recount`` recomputes the hunk counts from the body;
# ``-C1`` drops the required matching context to a single line so a dropped
# blank line no longer blocks application. Strict-first means a well-formed
# patch still applies exactly; only malformed ones fall through to the
# lenient pass. ``-C1`` (not ``-C0``) keeps one anchor line to reduce the
# chance of applying at the wrong location.
_APPLY_STRATEGIES: tuple[tuple[str, ...], ...] = (
    ("git", "apply", "--check", "-"),
    ("git", "apply", "--check", "--recount", "-C1", "-"),
)


def _try_apply_patch(*, repo_root: Path, patch: str) -> tuple[bool, str]:
    """Dry-run ``git apply --check`` on the patch, strict then lenient.

    Returns ``(applies_cleanly, error_message)``. Pure side-effect-free check
    — we never mutate ``repo_root`` here; the validate phase's TestRunner is
    responsible for the actual apply inside its own sandbox (which uses the
    same strict-then-lenient strategy — see ``_apply_patch_argv``).
    """
    if not patch.strip():
        return False, "empty patch"
    last_err = "git apply --check refused the patch"
    for argv in _APPLY_STRATEGIES:
        try:
            proc = subprocess.run(
                list(argv),
                input=patch.encode("utf-8"),
                cwd=str(repo_root),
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


def _apply_patch_argv() -> tuple[tuple[str, ...], ...]:
    """The actual-apply (non-``--check``) counterparts of ``_APPLY_STRATEGIES``,
    for a TestRunner that applies the patch for real. Same strict-then-lenient
    order."""
    return (
        ("git", "apply", "-"),
        ("git", "apply", "--recount", "-C1", "-"),
    )


def _sandbox_test_runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
    """Default :class:`TestRunner` — apply patch + run pytest in the sandbox.

    Intentionally minimal: detects Makefile / pyproject test command, falls
    back to ``pytest -x``. Real callers should override via the ``test_runner``
    argument for production runs that want richer parsing or per-repo
    quirks; tests substitute a mock.

    Imported lazily so unit tests that never invoke the runner don't pull
    podman into the import graph.
    """
    from lab.agent.sandbox import Sandbox, SandboxError

    root = Path(repo_root).resolve()
    if not root.is_dir():
        return False, f"repo_root {root} is not a directory"
    workspace_files: dict[str, bytes] = {"patch.diff": patch.encode("utf-8")}
    test_cmd = _detect_test_cmd(root)
    try:
        with Sandbox(workspace_files=workspace_files) as box:
            apply_res = box.exec(
                # strict first, then the lenient --recount -C1 fallback (see
                # _APPLY_STRATEGIES) so a correct-but-malformed LLM diff still
                # applies for validation.
                [
                    "sh",
                    "-c",
                    "cd /workspace && (git apply patch.diff || git apply --recount -C1 patch.diff)",
                ],
                timeout=30,
            )
            if apply_res.exit_code != 0:
                return False, (
                    "patch apply failed: "
                    + apply_res.stderr.decode("utf-8", errors="replace").strip()[:300]
                )
            test_res = box.exec(["sh", "-c", f"cd /workspace && {test_cmd}"], timeout=300)
            summary = test_res.stdout.decode("utf-8", errors="replace").strip().splitlines()
            last = summary[-1] if summary else ""
            return test_res.exit_code == 0, last[:300]
    except SandboxError as exc:
        return False, f"sandbox error: {exc}"


def _detect_test_cmd(repo_root: Path) -> str:
    """Pick a test command for ``repo_root`` — Makefile target, then pytest.

    Conservative: we only honour a Makefile ``test`` target when the
    Makefile exists and exposes one; otherwise we fall back to ``pytest -x``
    which works for the overwhelming majority of Python repos.
    """
    makefile = repo_root / "Makefile"
    if makefile.is_file():
        try:
            text = makefile.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        if re.search(r"^test\s*:", text, re.MULTILINE):
            return "make test"
    return "pytest -x"


# ---------------------------------------------------------------------------
# verifier_stage backend (ADR-042 test-grounded path; EXP-067 run_tests=True)
# ---------------------------------------------------------------------------


def _test_execution_backend(
    *,
    run_tests: bool,
    chosen: str | None,
    tests_passed: bool | None,
    summary: str,
) -> VerifierBackend:
    """Backend for the ``verifier_stage``: map the ``_validate`` phase's
    test-execution outcome onto a :class:`Verdict`.

    The verifier does NOT re-run tests (that would double the sandbox cost
    and re-apply the patch) — it reflects the already-computed validate-phase
    result, which IS the test-execution the ADR-042 patch row calls for:

    - ``run_tests=False`` → ``valid=False`` (patch emitted without validation —
      cannot reach verified trust; the EXP-067 ``run_tests=True`` path is the
      one that verifies);
    - no applicable patch → ``valid=False``;
    - ``tests_passed`` True → ``valid=True``; else ``valid=False`` with the
      pytest tail in the reason.
    """

    def backend(_claim: str, _context: str) -> Verdict:
        if not run_tests:
            return Verdict(
                valid=False,
                reason="run_tests=False: patch emitted without test-execution verification",
            )
        if chosen is None:
            return Verdict(valid=False, reason="no applicable patch to validate")
        if tests_passed:
            return Verdict(valid=True, reason=f"tests passed: {summary}".rstrip(": "))
        return Verdict(valid=False, reason=f"tests failed: {summary}".rstrip(": "))

    return backend


def agentless(
    *,
    repo_root: str,
    issue: str,
    config: AgentlessConfig | None = None,
    judge: Judge | None = None,
    test_runner: TestRunner | None = None,
    litellm_key: str | None = None,
) -> AgentlessResult:
    """Run the three-phase Agentless pipeline against ``repo_root``.

    Args:
        repo_root: directory holding the repo under test. Must exist.
        issue: free-text issue description (SWE-bench-style problem statement).
        config: :class:`AgentlessConfig`. Defaults applied when ``None``.
        judge: reserved for future audit-style scoring hooks. The body does
            not currently consult it; the parameter exists to keep the
            signature stable for :func:`lab.bodies.plan_then_execute.compose`
            and friends.
        test_runner: optional :class:`TestRunner` override. Production runs
            should keep the default (podman sandbox); tests pass a mock.
        litellm_key: override the configured LiteLLM key.

    Returns:
        :class:`AgentlessResult` with localization, every patch tried, the
        chosen patch (last successfully-applied attempt), and the validation
        verdict (``None`` when ``run_tests=False``).
    """
    cfg = config or AgentlessConfig()
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    root = Path(repo_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"repo_root {root} is not a directory")
    _ = judge  # currently unused; reserved hook

    # Compose-time gate (ADR-014 §5): fail fast unless a verifier_stage runs
    # after this REQUIRED body.
    assert_verifier_wired(body_name="agentless", stages=_PIPELINE_STAGES)

    # ------------------------------------------------------------------
    # Phase 1 — localize
    # ------------------------------------------------------------------
    localize_user = _build_localize_user(repo_root=root, issue=issue, config=cfg)
    localize_res = _llm_call(
        settings=settings,
        litellm_key=key,
        system=_LOCALIZE_SYSTEM,
        user=localize_user,
        actor="agentless_localize",
        model=cfg.model,
        timeout=cfg.timeout,
    )
    localize_raw = _final_assistant(localize_res)
    files, functions, localize_reason = _parse_localize_json(localize_raw)

    if not files:
        return AgentlessResult(
            localized_files=[],
            localized_functions=functions,
            patches_tried=[],
            chosen_patch=None,
            tests_passed=None if not cfg.run_tests else False,
            reason=(
                "localize phase returned no files; cannot proceed to repair. "
                f"raw response: {localize_reason}"
            ),
            verifier_verdict=verify_emission(
                backend=_test_execution_backend(
                    run_tests=cfg.run_tests, chosen=None, tests_passed=None, summary=""
                ),
                claim="",
                context="localize phase returned no files",
            ),
        )

    # ------------------------------------------------------------------
    # Phase 2 — repair (iterate on apply failure)
    # ------------------------------------------------------------------
    patches_tried: list[str] = []
    apply_failures: list[str] = []
    chosen: str | None = None
    repair_stop_reason = ""
    for attempt in range(cfg.max_repair_attempts):
        repair_user = _build_repair_user(
            repo_root=root,
            issue=issue,
            files=files,
            functions=functions,
            prior_failures=apply_failures,
        )
        repair_res = _llm_call(
            settings=settings,
            litellm_key=key,
            system=_REPAIR_SYSTEM,
            user=repair_user,
            actor="agentless_repair",
            model=cfg.model,
            timeout=cfg.timeout,
        )
        raw = _final_assistant(repair_res)
        patch = _strip_diff_fence(raw)
        patches_tried.append(patch)
        applies, err = _try_apply_patch(repo_root=root, patch=patch)
        if applies:
            chosen = patch
            repair_stop_reason = f"applied on attempt {attempt + 1}"
            break
        apply_failures.append(err)
        repair_stop_reason = (
            f"all {cfg.max_repair_attempts} repair attempts failed git apply --check"
        )

    # ------------------------------------------------------------------
    # Phase 3 — validate
    # ------------------------------------------------------------------
    tests_passed: bool | None
    validate_summary = ""
    if not cfg.run_tests:
        tests_passed = None
    elif chosen is None:
        tests_passed = False
        validate_summary = "no applicable patch to validate"
    else:
        runner = test_runner or _sandbox_test_runner
        tests_passed, validate_summary = runner(repo_root=str(root), patch=chosen)

    reason_parts = [
        f"localized {len(files)} file(s), {len(functions)} function(s)",
        repair_stop_reason or "no repair attempted",
    ]
    if cfg.run_tests:
        if chosen is None:
            reason_parts.append("validate skipped: no patch")
        else:
            reason_parts.append(
                "tests passed" if tests_passed else f"tests failed: {validate_summary}"
            )
    if localize_reason:
        reason_parts.append(f"localize: {localize_reason}")

    # verifier_stage (ADR-042): the emitted patch's claim to fix the issue is
    # verified by test-execution. Reflects the _validate phase outcome.
    verdict = verify_emission(
        backend=_test_execution_backend(
            run_tests=cfg.run_tests,
            chosen=chosen,
            tests_passed=tests_passed,
            summary=validate_summary,
        ),
        claim=chosen or "",
        context=validate_summary,
    )
    return AgentlessResult(
        localized_files=files,
        localized_functions=functions,
        patches_tried=patches_tried,
        chosen_patch=chosen,
        tests_passed=tests_passed,
        reason=" | ".join(p for p in reason_parts if p),
        verifier_verdict=verdict,
    )


__all__ = [
    "AgentlessConfig",
    "AgentlessResult",
    "TestRunner",
    "agentless",
]
