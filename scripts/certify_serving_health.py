#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=serving-health cert; two short completion calls, no sweep
# EXP_PERSISTENCE_EXEMPT  # serving-health cert, not an experiment sweep
"""Serving-health cert — proves the serving stack surfaces a REASONING model's answer.

The load-bearing claim: the lab serving stack (LiteLLM proxy at
``localhost:14000`` → local engines) is reachable AND a reasoning model's answer
is *actually surfaced*. The guarded regression is the **gpt-oss / reasoning-model
empty-content class** (fixed in ``certify_execution_fabric.py``): a reasoning
model spends tokens on a reasoning channel before the final answer channel, so a
too-small ``max_tokens`` truncates with ``finish_reason=length`` and an EMPTY
``content`` — the answer never lands. The fix is two-fold: (1) give adequate
``max_tokens`` so the final channel emits, and (2) fall back to
``reasoning_content`` for models that state the answer only inside reasoning.

This cert asserts, on the REAL dispatch path through :func:`lab_completion`
(the audited chokepoint), two completions to a reasoning model:

* ``serving_reachable`` — the adequate-budget call returns a response with a
  choice. If the proxy/engine is unreachable the cert FAILS-CLOSED
  (``ran=False``) — it never silently skips.
* ``answer_surfaced`` — with adequate ``max_tokens`` the answer (17 + 25 = 42) is
  surfaced via ``content`` OR the ``reasoning_content`` fallback. THE real
  observable of the fix.
* ``tiny_budget_fails`` — POSITIVE CONTROL + embedded falsifiability: the SAME
  prompt with a too-small ``max_tokens`` truncates (``finish_reason=length``) and
  does NOT surface 42. This reproduces the exact failure the fix guards, proving
  (a) the model genuinely needs the budget (so ``answer_surfaced`` is not a dead
  pass) and (b) the cert would go RED if the serving path regressed to a tight
  budget. The CPU pytest
  ``packages/lab-platform/tests/test_serving_health_cert.py`` additionally proves
  the ``reasoning_content`` FALLBACK is load-bearing (drop it → answer lost).

The cert PASSES iff reachable AND the answer surfaces under an adequate budget
AND the tiny-budget control reproduces the failure. Best-effort real run — if the
serving stack is busy/absent, it fails-closed and says so.

This driver makes plain completion calls only (no tool surface) — ADR-039 N/A.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lab.platform.cert_registry import REPO_ROOT
from lab.platform.exec_fabric_cert import EQUIV_PROMPT, EQUIV_REFERENCE, extract_integer

ARTIFACT = Path("analysis/serving-health-cert.json")
ACTOR = "serving-health-cert"

#: A local reasoning model (tier-0 ollama; reasoning channel + content channel).
#: Default is chosen so the cert loads no big model onto the contended 12 GB GPU
#: beyond a ~5 GB ollama hot-swap and touches no spend ledger (tier-0).
DEFAULT_MODEL = "deepseek-r1-7b"
#: Adequate budget: enough headroom for the reasoning channel to finish and the
#: final answer channel to emit.
ADEQUATE_MAX_TOKENS = 2048
#: The failure-mode budget: too small for a reasoning model to reach its answer.
TINY_MAX_TOKENS = 16


def _candidate_env_files() -> list[Path]:
    """``.env`` locations to source, in priority order.

    ``REPO_ROOT`` here is the worktree root, which has no ``.env`` — worktrees
    share the main checkout's config. Resolve the main checkout via the git
    common dir so a hand run from a worktree still finds the keys.
    """
    candidates = [REPO_ROOT / ".env"]
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout.strip()
        if common:
            main_root = (REPO_ROOT / common).resolve().parent
            candidates.append(main_root / ".env")
    except (subprocess.SubprocessError, OSError):
        pass
    return candidates


_VAR_REF = re.compile(r"\$\{(\w+)\}|\$(\w+)")


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Parse ``KEY=VALUE`` lines into a dict, expanding ``${VAR}`` references.

    The lab ``.env`` defines ``LAB_LITELLM_KEY=${LITELLM_MASTER_KEY}`` — a shell
    variable reference, not a literal — so a naive parser would ship the string
    ``${LITELLM_MASTER_KEY}`` as the bearer token (→ 401). Expand references
    against the values already parsed in this file, then ``os.environ``.
    """
    values: dict[str, str] = {}
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.strip().strip('"').strip("'")

        def _sub(m: re.Match[str]) -> str:
            name = m.group(1) or m.group(2)
            return values.get(name) or os.environ.get(name, "")

        values[key.strip()] = _VAR_REF.sub(_sub, val)
    return values


def _load_env() -> None:
    """Populate LAB_LITELLM_URL / LAB_LITELLM_KEY from the repo ``.env``.

    ``lab_completion`` reads these from ``os.environ``; a hand run (not via
    lab-dispatch) must source them itself. Existing env wins; only fills gaps.
    """
    for env_path in _candidate_env_files():
        if not env_path.is_file():
            continue
        parsed = _parse_env_file(env_path)
        for key in ("LAB_LITELLM_URL", "LAB_LITELLM_KEY"):
            if parsed.get(key) and not os.environ.get(key):
                os.environ[key] = parsed[key]


def surface_answer(message: dict[str, Any]) -> int | None:
    """Surface the model's integer answer: content channel, then reasoning fallback.

    This is the fix under test: prefer ``content``; fall back to
    ``reasoning_content`` for reasoning models that leave ``content`` empty. A
    regression that drops the fallback loses the answer for such models (proven in
    the companion CPU pytest).
    """
    answer = extract_integer(message.get("content"))
    if answer is None:
        answer = extract_integer(message.get("reasoning_content"))
    return answer


@dataclass
class CallOutcome:
    max_tokens: int
    surfaced: int | None = None
    content_empty: bool = True
    finish_reason: str | None = None
    response_model: str = ""
    error: str | None = None


@dataclass
class Cert:
    generated_at: str
    model: str
    ran: bool = True
    passed: bool = False
    error: str | None = None
    checks: dict[str, bool] = field(default_factory=dict)
    detail: dict[str, Any] = field(default_factory=dict)


def _one_call(model: str, max_tokens: int, timeout_sec: int) -> CallOutcome:
    from lab.platform.litellm_client import lab_completion

    out = CallOutcome(max_tokens=max_tokens)
    try:
        data = lab_completion(
            model=model,
            messages=[{"role": "user", "content": EQUIV_PROMPT}],
            actor=ACTOR,
            purpose="serving-health cert",
            temperature=0.0,
            max_tokens=max_tokens,
            seed=7,
            timeout_sec=timeout_sec,
        )
    except Exception as exc:  # transport / proxy / key error — recorded, fail-closed upstream
        out.error = f"{type(exc).__name__}: {exc}"
        return out
    choices = data.get("choices") or []
    message = choices[0].get("message", {}) if choices else {}
    content = message.get("content")
    out.content_empty = not (isinstance(content, str) and content.strip())
    out.finish_reason = choices[0].get("finish_reason") if choices else None
    out.response_model = str(data.get("model") or "")
    out.surfaced = surface_answer(message) if choices else None
    return out


def run(*, model: str, timeout_sec: int) -> Cert:
    _load_env()
    cert = Cert(generated_at=datetime.now(UTC).isoformat(), model=model)

    # The real, adequate-budget call — this both proves reachability and the fix.
    good = _one_call(model, ADEQUATE_MAX_TOKENS, timeout_sec)
    cert.detail["adequate_call"] = asdict(good)
    if good.error is not None:
        cert.ran = False
        cert.passed = False
        cert.error = f"serving stack unreachable: {good.error}"
        cert.checks["serving_reachable"] = False
        return cert
    cert.checks["serving_reachable"] = True
    cert.checks["answer_surfaced"] = good.surfaced == EQUIV_REFERENCE

    # POSITIVE CONTROL + falsifiability: the too-small budget reproduces the
    # empty-content failure the fix guards. A reasoning model with 16 tokens
    # truncates (finish_reason=length) and does not surface 42.
    bad = _one_call(model, TINY_MAX_TOKENS, timeout_sec)
    cert.detail["tiny_call"] = asdict(bad)
    if bad.error is not None:
        # Reachable a moment ago; a transport error only on the control call is
        # flaky infra, not a proven control. Record honestly; do not fake it.
        cert.checks["tiny_budget_fails"] = False
        cert.detail["tiny_call_note"] = "control call errored; cannot confirm failure mode"
    else:
        cert.checks["tiny_budget_fails"] = bad.surfaced != EQUIV_REFERENCE

    cert.passed = all(cert.checks.values())
    return cert


def write_artifact(cert: Cert) -> None:
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(asdict(cert), indent=2) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default=DEFAULT_MODEL, help="reasoning model alias to probe")
    ap.add_argument("--timeout-sec", type=int, default=180, help="per-completion timeout")
    args = ap.parse_args()
    cert = run(model=args.model, timeout_sec=args.timeout_sec)
    write_artifact(cert)
    print(
        f"passed={cert.passed} ran={cert.ran} model={cert.model} "
        + " ".join(f"{k}={v}" for k, v in cert.checks.items())
    )
    if cert.error:
        print(f"error: {cert.error}")
    print(f"artifact: {ARTIFACT}")
    return 0 if cert.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
