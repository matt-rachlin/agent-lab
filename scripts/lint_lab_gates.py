# ruff: noqa: SIM102
"""Unified lab dispatch-gate linter — one AST pass, one report.

This consolidates the four historical gate linters into a single tool:

* ``labjobs``          — a job script must be observable as a labjob: EITHER
                         wire ``ExpRun(...)`` (which, since ADR-077 v2, owns a
                         ``lab.platform.labjobs.Job`` + a ``cells`` bar), OR
                         hand-wire ``lab.platform.labjobs.Job`` + a progress
                         ``bar`` + ``bar.update(...)`` in a loop.
* ``persistence``      — a sweep driver must wire
                         ``lab.platform.exp_persistence.ExpRun`` +
                         ``record_cell(...)`` in a loop.
* ``completion``       — a lab script/package module must not issue raw
                         ``.post(..., "/v1/chat/completions", ...)`` calls;
                         route through ``lab_completion`` (ADR-035).
* ``containerization`` — a dispatchable agent-surface script must declare a
                         valid ``# CONTAINER_SPEC: conf/agents/<spec>.yaml``
                         (ADR-039).
* ``contamination``    — a task-suite YAML under ``tasks/`` must carry a
                         ``metadata.contamination_check`` block
                         (docs/protocols/contamination-check.md §6). This is the
                         only YAML (non-AST) gate.

Each gate applies only to the paths it governs (see ``GATE_PATTERNS``). In
``--auto`` mode (the default, used by the single unified pre-commit hook) the
linter runs, per file, exactly the gates whose path pattern matches — so a
``packages/lab-*/src`` module is only completion-checked, while a
``scripts/exp042_*.py`` driver is checked by all four. Pass ``--gate NAME``
(repeatable) to force specific gates on every path regardless of pattern; the
four back-compat wrapper scripts (``lint_labjobs_usage.py`` et al., still
invoked by ``~/scripts/lab-dispatch``) use this mode.

Exemptions — a single unified syntax, plus the four legacy markers (still
honored so existing scripts need no migration):

    # LAB_GATES: exempt=labjobs,persistence reason=<why>
    # LAB_GATES: exempt=all reason=<why>

    # LABJOBS_EXEMPT             (== exempt=labjobs)
    # EXP_PERSISTENCE_EXEMPT     (== exempt=persistence)
    # LAB_COMPLETION_EXEMPT      (== exempt=completion)
    # ADR039_EXEMPT              (== exempt=containerization)

Exit codes:

- 0 → all applicable gates pass (or are exempt)
- 1 → at least one gate failed
- 2 → a file could not be parsed (syntax error)

Usage:

    python scripts/lint_lab_gates.py <path.py> [<path2.py> ...]
    python scripts/lint_lab_gates.py --gate labjobs <path.py>
    python scripts/lint_lab_gates.py --json <path.py>
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

CHAT_PATH = "/v1/chat/completions"

# Canonical gate name -> (legacy exemption marker, path applicability regex).
# The path regexes match the four historical pre-commit ``files:`` patterns,
# applied against the repo-relative POSIX path.
GATE_PATTERNS: dict[str, re.Pattern[str]] = {
    "labjobs": re.compile(r"scripts/(exp\d+.*|build_.*|.*_perturbed_twin)\.py"),
    "persistence": re.compile(r"scripts/(exp\d+.*|build_.*|.*_perturbed_twin)\.py"),
    # CDX-04: the four *_perturbed_twin.py drivers issue raw completion calls and
    # were never completion-checked (they don't start with exp/build_). Cover
    # them explicitly alongside the exp/build scripts + all lab-* package modules.
    "completion": re.compile(
        r"(scripts/(exp|build_).*|scripts/.*_perturbed_twin|packages/lab-.*/src/.*)\.py"
    ),
    "containerization": re.compile(r"scripts/.*\.py"),
    "contamination": re.compile(r"tasks/.*\.ya?ml"),
}

# Gates that inspect YAML content rather than a parsed Python AST. These do not
# require (and are not offered) the AST; they read ``source`` directly.
YAML_GATES: frozenset[str] = frozenset({"contamination"})

# File suffixes any gate in this linter can apply to.
_LINTABLE_SUFFIXES: frozenset[str] = frozenset({".py", ".yaml", ".yml"})

LEGACY_MARKERS: dict[str, str] = {
    "labjobs": "# LABJOBS_EXEMPT",
    "persistence": "# EXP_PERSISTENCE_EXEMPT",
    "completion": "# LAB_COMPLETION_EXEMPT",
    "containerization": "# ADR039_EXEMPT",
}

# Accept a few friendly aliases on the --gate flag and in the unified marker.
GATE_ALIASES: dict[str, str] = {
    "labjobs": "labjobs",
    "persistence": "persistence",
    "exp_persistence": "persistence",
    "completion": "completion",
    "lab_completion": "completion",
    "containerization": "containerization",
    "adr039": "containerization",
    "container": "containerization",
    "contamination": "contamination",
    "contam": "contamination",
}

ALL_GATES = tuple(GATE_PATTERNS)

_UNIFIED_RE = re.compile(r"#\s*LAB_GATES:\s*exempt=([A-Za-z0-9_,]+)")


# ---------------------------------------------------------------------------
# Path applicability
# ---------------------------------------------------------------------------


def _relpath(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _gate_applies(gate: str, rel: str) -> bool:
    return re.fullmatch(GATE_PATTERNS[gate], rel) is not None


# ---------------------------------------------------------------------------
# Exemption parsing (unified marker + four legacy markers)
# ---------------------------------------------------------------------------


def _exempt_gates(source: str) -> dict[str, str]:
    """Return {gate: reason} for every gate this source exempts."""
    exempt: dict[str, str] = {}
    for m in _UNIFIED_RE.finditer(source):
        raw = m.group(1)
        tokens = [t.strip() for t in raw.split(",") if t.strip()]
        for tok in tokens:
            if tok == "all":
                for g in ALL_GATES:
                    exempt.setdefault(g, "LAB_GATES: exempt=all")
                continue
            canon = GATE_ALIASES.get(tok.lower())
            if canon:
                exempt.setdefault(canon, f"LAB_GATES: exempt={tok}")
    for gate, marker in LEGACY_MARKERS.items():
        if marker in source:
            exempt.setdefault(gate, f"legacy marker {marker!r}")
    return exempt


# ---------------------------------------------------------------------------
# AST helpers (shared by labjobs + persistence gates)
# ---------------------------------------------------------------------------


def _walk_loop_bodies(tree: ast.AST) -> list[ast.AST]:
    out: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.For | ast.AsyncFor | ast.While):
            for child in node.body:
                out.append(child)
                out.extend(ast.walk(child))
    return out


def _imports_module(tree: ast.AST, prefix: str) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.startswith(prefix):
                return True
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(prefix):
                    return True
    return False


#: Classmethod factories that construct an instance just as `Name(...)` does.
#: ``Job.submit`` / ``Job.adopt`` are the *canonical* v2 entry points (ADR-077);
#: without them the gate rejected the exact API the runbook and the wire-labjobs
#: skill teach — docs and gate disagreeing is worse than either being wrong.
_CTOR_FACTORIES = ("submit", "adopt", "attach", "from_env")


def _calls_ctor(tree: ast.AST, name: str) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == name:
                return True
            if isinstance(func, ast.Attribute) and func.attr == name:
                return True
            if (
                isinstance(func, ast.Attribute)
                and func.attr in _CTOR_FACTORIES
                and isinstance(func.value, ast.Name)
                and func.value.id == name
            ):
                return True
    return False


def _has_method_call(tree: ast.AST, attr: str) -> bool:
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == attr
        ):
            return True
    return False


def _has_method_call_in_loop(
    tree: ast.AST, attr: str | tuple[str, ...], *, allow_progress_name: bool = False
) -> bool:
    attrs = (attr,) if isinstance(attr, str) else attr
    for node in _walk_loop_bodies(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in attrs:
                return True
            if allow_progress_name and isinstance(func, ast.Name) and "progress" in func.id.lower():
                return True
    # Callback pattern: a progress/callback/_on_* function that itself calls
    # the method — used by threaded helpers (e.g. _embed_batches(progress_cb=)).
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and (
            "progress" in node.name.lower()
            or "callback" in node.name.lower()
            or node.name.startswith("_on_")
        ):
            for child in ast.walk(node):
                if (
                    isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Attribute)
                    and child.func.attr in attrs
                ):
                    return True
    return False


# ---------------------------------------------------------------------------
# Per-gate check functions — return a list of error strings (empty == pass)
# ---------------------------------------------------------------------------


def _check_labjobs(tree: ast.AST, source: str, path: Path) -> list[str]:
    # ADR-077 v2: ``ExpRun`` now owns a labjobs ``Job`` (it adopts the
    # dispatch-registered job or submits an ``experiment`` one, drives a ``cells``
    # bar, and links the MLflow run). So a sweep that satisfies the persistence
    # invariant is already a visible labjob — accept ``ExpRun(...)`` in lieu of the
    # hand-wired Job+bar form.
    # NOTE (2026-07-15): ExpRun + a hand-wired Job mints TWO cards for one run
    # (ADR-077 §2's headline defect). 26 dormant EXP drivers still do this. It is
    # deliberately NOT an error here: refusing them at dispatch would block a
    # re-run with no quick fix available for the ones whose Job carries an extra
    # bar (a checkout/repos bar, say) — see ADR-077 §Amendment (c). Use
    # `ExpRun.job` to hang those bars on the owned card, then delete the Job.
    if _calls_ctor(tree, "ExpRun"):
        return []
    errors: list[str] = []
    if not _imports_module(tree, "lab.platform.labjobs"):
        errors.append("missing `from lab.platform.labjobs import Job`")
    if not _calls_ctor(tree, "Job"):
        errors.append("no `Job.submit(...)` / `Job.adopt(...)` / `Job(...)` instantiation found")
    if not _has_method_call(tree, "bar"):
        errors.append("no `Job.bar(...)` call found")
    # advance/fail are the v2 idiom (and what the runbook + wire-labjobs skill
    # teach); update is the v1 form. All three drive the same bar — accept any.
    if not _has_method_call_in_loop(tree, ("update", "advance", "fail"), allow_progress_name=True):
        errors.append(
            "no `bar.update(...)` / `bar.advance(...)` call inside a loop (or "
            "callback) — user sees a static bar at zero, indistinguishable from "
            "a wedged job"
        )
    if errors:
        errors.append(
            "accepted forms (ADR-077 v2): EITHER wire `ExpRun(...)` (now owns a "
            "labjobs Job + cells bar), OR `Job.submit(...)`/`Job.adopt(...)` + "
            "`job.bar(...)` + `bar.advance(...)` inside a loop"
        )
    return errors


def _check_persistence(tree: ast.AST, source: str, path: Path) -> list[str]:
    errors: list[str] = []
    if not _imports_module(tree, "lab.platform.exp_persistence"):
        errors.append("missing `from lab.platform.exp_persistence import ExpRun`")
    if not _calls_ctor(tree, "ExpRun"):
        errors.append("no `ExpRun(...)` instantiation found")
    if not _has_method_call_in_loop(tree, "record_cell"):
        errors.append(
            "no `ExpRun.record_cell(...)` call inside a loop — without per-cell "
            "persistence, a process death (kill, OOM, restart) destroys the whole sweep"
        )
    return errors


def _expr_has_chat_path(node: ast.AST) -> bool:
    """True iff an expression statically contains the chat-completions path.

    Covers a str constant, an f-string, and a ``+``-concatenation whose parts do
    — recursively, so ``base.rstrip("/") + "/v1/chat/completions"`` is detected.
    """
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and CHAT_PATH in node.value
    if isinstance(node, ast.JoinedStr):
        return any(
            isinstance(v, ast.Constant) and isinstance(v.value, str) and CHAT_PATH in v.value
            for v in node.values
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _expr_has_chat_path(node.left) or _expr_has_chat_path(node.right)
    return False


def _check_completion(tree: ast.AST, source: str, path: Path) -> list[str]:
    errors: list[str] = []

    # CDX-04: the active judge client builds the URL into a variable
    #   url = settings.litellm_url.rstrip("/") + "/v1/chat/completions"
    #   r = httpx.post(url, ...)
    # so inspecting only the literal .post arg misses it. Data-flow-lite: collect
    # every name bound (anywhere in the module) to an expression that statically
    # contains the chat path, then treat a .post whose URL arg is such a name as
    # a raw completion call — the same violation, one indirection deep.
    tainted: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and _expr_has_chat_path(node.value):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    tainted.add(tgt.id)
        elif (
            isinstance(node, ast.AnnAssign)
            and node.value is not None
            and _expr_has_chat_path(node.value)
            and isinstance(node.target, ast.Name)
        ):
            tainted.add(node.target.id)

    def _is_raw_url(arg: ast.AST) -> bool:
        if _expr_has_chat_path(arg):
            return True
        return isinstance(arg, ast.Name) and arg.id in tainted

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr != "post":
            continue
        url_exprs: list[ast.AST] = list(node.args)
        url_exprs += [kw.value for kw in node.keywords if kw.arg == "url"]
        if any(_is_raw_url(a) for a in url_exprs):
            errors.append(
                f"line {node.lineno}: raw `.post(...)` to '...{CHAT_PATH}' "
                "(literal, f-string, concat, or a URL built into a variable) — "
                "migrate to `lab.platform.litellm_client.lab_completion(...)` so the "
                "call is spend-authorized, usage-traced, and frontier-audited"
            )
    return errors


def _check_containerization(tree: ast.AST, source: str, path: Path) -> list[str]:
    # Reuse the exact detection the runtime dispatch gate uses so commit-time
    # and dispatch-time agree. Imported lazily so the AST-only gates don't
    # require lab to be importable.
    from lab.platform.container_spec import ContainerSpecError, load_spec
    from lab.platform.dispatch import _check_container_spec, _detect_agent_surface

    is_agent, reason = _detect_agent_surface(path)
    if not is_agent:
        return []
    declared, detail = _check_container_spec(path)
    if not declared:
        return [
            f"{reason}, but {detail} — add "
            "`# CONTAINER_SPEC: conf/agents/<spec>.yaml` (file must exist) so the "
            "script is dispatched into the gVisor sandbox (ADR-039)"
        ]
    # Spec is declared and exists. Load it to validate structural rules such
    # as ADR-052 egress containment (default-deny + allowlist requires an
    # internal podman network). This catches spec YAML regressions at commit
    # time even when no referencing script is changed.
    try:
        load_spec(detail)
    except ContainerSpecError as exc:
        return [f"{reason}, and declares spec {detail}, but the spec is invalid: {exc}"]
    return []


def _check_contamination(source: str, path: Path) -> list[str]:
    """A task-suite YAML must carry a ``metadata.contamination_check`` block.

    docs/protocols/contamination-check.md §6 mandates it on every task YAML so
    a contamination check is recorded (honestly ``status: not_run`` if none has
    been executed) before a suite drives any claim. YAML-only: no AST.
    """
    import yaml  # lazy: keep the AST-only gates importable without PyYAML

    try:
        raw = yaml.safe_load(source)
    except yaml.YAMLError as exc:
        return [f"YAML parse error: {exc}"]
    if not isinstance(raw, dict):
        return [
            "task-suite file must be a YAML mapping carrying a "
            "`metadata.contamination_check` block (contamination-check.md §6)"
        ]
    meta = raw.get("metadata")
    if not isinstance(meta, dict) or "contamination_check" not in meta:
        return [
            "missing `metadata.contamination_check` block — every task suite "
            "YAML must record a contamination check "
            "(docs/protocols/contamination-check.md §6); use `status: not_run` "
            "honestly if no check has run, but the block must be present"
        ]
    cc = meta.get("contamination_check")
    if not isinstance(cc, dict):
        return [
            "`metadata.contamination_check` must be a mapping "
            "(status/method/result/notes per contamination-check.md §6)"
        ]
    return []


_CHECKERS = {
    "labjobs": _check_labjobs,
    "persistence": _check_persistence,
    "completion": _check_completion,
    "containerization": _check_containerization,
}


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


@dataclass
class GateResult:
    gate: str
    passed: bool = False
    exempt: bool = False
    exempt_reason: str = ""
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "gate": self.gate,
            "passed": self.passed,
            "exempt": self.exempt,
            "exempt_reason": self.exempt_reason,
            "errors": self.errors,
        }


@dataclass
class FileReport:
    path: str
    gates: list[GateResult] = field(default_factory=list)
    parse_error: str | None = None

    @property
    def passed(self) -> bool:
        if self.parse_error is not None:
            return False
        return all(g.passed for g in self.gates)

    def as_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "passed": self.passed,
            "parse_error": self.parse_error,
            "gates": [g.as_dict() for g in self.gates],
        }


def lint_file(path: Path, gates: list[str]) -> FileReport:
    """Run ``gates`` against ``path``. Gate applicability is the caller's
    concern — ``gates`` is already the resolved list to run."""
    report = FileReport(path=str(path))
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        report.parse_error = f"read failure: {exc}"
        return report

    exemptions = _exempt_gates(source)

    tree: ast.AST | None = None
    # Only parse if at least one non-exempt AST gate is in play. YAML gates
    # (contamination) read ``source`` directly and never need the AST — so a
    # tasks/*.yaml file is not run through ``ast.parse``.
    needs_ast = any(g not in exemptions and g not in YAML_GATES for g in gates)
    if needs_ast:
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            report.parse_error = f"syntax error: {exc}"
            return report

    for gate in gates:
        res = GateResult(gate=gate)
        if gate in exemptions:
            res.exempt = True
            res.passed = True
            res.exempt_reason = exemptions[gate]
        elif gate in YAML_GATES:
            errs = _check_contamination(source, path)
            res.errors = errs
            res.passed = not errs
        else:
            assert tree is not None
            errs = _CHECKERS[gate](tree, source, path)
            res.errors = errs
            res.passed = not errs
        report.gates.append(res)
    return report


def _resolve_gates(path: Path, forced: list[str]) -> list[str]:
    if forced:
        return forced
    rel = _relpath(path)
    return [g for g in ALL_GATES if _gate_applies(g, rel)]


def _format_human(report: FileReport) -> str:
    if report.parse_error is not None:
        return f"FAIL {report.path}\n  - {report.parse_error}"
    if not report.gates:
        return f"skip {report.path} (no applicable gates)"
    if report.passed:
        exempt_bits = [g.gate for g in report.gates if g.exempt]
        suffix = f" (exempt: {', '.join(exempt_bits)})" if exempt_bits else ""
        return f"OK   {report.path}{suffix}"
    lines = [f"FAIL {report.path}"]
    for g in report.gates:
        if g.passed:
            continue
        for err in g.errors:
            lines.append(f"  - [{g.gate}] {err}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Unified lab dispatch-gate linter.")
    p.add_argument("paths", type=Path, nargs="+", help="script/module paths to lint")
    p.add_argument(
        "--gate",
        action="append",
        default=[],
        metavar="NAME",
        help=(
            "Force a specific gate on every path (repeatable). "
            f"Names: {', '.join(ALL_GATES)}. Default: auto by path pattern."
        ),
    )
    p.add_argument("--json", action="store_true", help="emit JSON for programmatic use")
    args = p.parse_args(argv)

    forced: list[str] = []
    for g in args.gate:
        canon = GATE_ALIASES.get(g.lower())
        if canon is None:
            p.error(f"unknown gate {g!r}; choose from {', '.join(ALL_GATES)}")
        if canon not in forced:
            forced.append(canon)

    reports: list[FileReport] = []
    for path in args.paths:
        # Only .py (AST gates) and .yaml/.yml (contamination gate) carry gates;
        # silently skip anything else so the caller can hand us a mixed list.
        if path.suffix not in _LINTABLE_SUFFIXES:
            continue
        gates = _resolve_gates(path, forced)
        if not gates:
            continue
        reports.append(lint_file(path, gates))

    syntax_failed = any(
        r.parse_error is not None and r.parse_error.startswith("syntax error") for r in reports
    )
    any_failed = any(not r.passed for r in reports)

    if args.json:
        print(json.dumps([r.as_dict() for r in reports], indent=2))
    else:
        for r in reports:
            print(_format_human(r), file=sys.stderr)
        if any_failed:
            print(
                "\nBypass a genuinely-inapplicable gate with a marker comment:\n"
                "  # LAB_GATES: exempt=<gate>[,<gate>] reason=<why>\n"
                "(the four legacy markers are still honored). Markers are logged "
                "in the dispatcher's audit trail.",
                file=sys.stderr,
            )

    if syntax_failed:
        return 2
    return 1 if any_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
