"""``hypothesis_check`` — property-based code verification via Hypothesis.

The model emits a Python function + a property assertion + a strategy
(or strategy spec). We run Hypothesis against the property, return a
structured ``{status, counterexample, n_examples, error}`` dict. The
verdict is probabilistic-but-objective: Hypothesis explored N random
inputs and either found a refuting counterexample or exhausted its
budget without finding one.

This is the closest analog to ADR-029's ``lean_check`` for the code
domain: the agent claims "this function satisfies property P," and the
tool either:

- **refutes** the claim with a minimal counterexample
  (`status="refuted"`), OR
- **fails to refute** within N examples (`status="held"` —
  probabilistic confirmation, not proof).

Per ADR-013, this is ``side_effect = "external_read"`` because we
exec the agent's emitted Python in a subprocess with a tmpdir cleanup
on completion — same isolation pattern as ``lean_check``. The agent
sees a clean dict; sandbox failures are results, not exceptions.

Run as a FastMCP stdio server::

    python -m lab.agent.tools.hypothesis_check

Failure modes (every one returns a clean dict, never raises):

* ``hypothesis`` not importable in the worker venv: ``status="unavailable",
  reason="hypothesis missing"``.
* SyntaxError in the emitted code: ``status="parse_error", error=<msg>``.
* Hypothesis found a refuting input: ``status="refuted",
  counterexample=<repr>, ...``.
* Hypothesis exhausted ``n_examples`` without refutation:
  ``status="held", verified=True``.
* Wall-clock timeout: ``status="timed_out", verified=False``.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MAX_TIMEOUT_SEC = 60
DEFAULT_TIMEOUT_SEC = 15
DEFAULT_N_EXAMPLES = 200

# Sandbox runner: writes the agent's code + property + strategy into a
# tempfile, runs Hypothesis, emits a single-line JSON verdict on stdout.
_RUNNER_TEMPLATE = textwrap.dedent(
    """\
    import json, sys, traceback
    try:
        from hypothesis import given, settings, strategies as st, errors as h_errors
    except ImportError:
        print(json.dumps({{"status":"unavailable","reason":"hypothesis missing"}}))
        sys.exit(0)

    {function_source}

    {strategy_source}

    @given({strategy_call})
    @settings(max_examples={n_examples}, deadline=None)
    def _hyp_property({arg_names}):
        {property_body}

    try:
        _hyp_property()
        print(json.dumps({{"status":"held","verified":True,"n_examples":{n_examples}}}))
    except h_errors.FailedHealthCheck as exc:
        print(json.dumps({{"status":"unhealthy","error":str(exc)}}))
    except Exception as exc:
        msg = traceback.format_exception(type(exc), exc, exc.__traceback__)
        body = "".join(msg)[-2000:]
        print(json.dumps({{"status":"refuted","verified":False,
                           "counterexample":body}}))
    """
)


def hypothesis_check(
    *,
    function_source: str,
    property_body: str,
    arg_names: str = "x",
    strategy_source: str = "",
    strategy_call: str = "st.integers()",
    n_examples: int = DEFAULT_N_EXAMPLES,
    timeout_sec: int = DEFAULT_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Run Hypothesis against an agent-emitted code + property.

    Args:
        function_source: Python source defining the function(s) under
            test. Top-level code; must define everything used by
            ``property_body``.
        property_body: A single-line assertion body. Use ``assert ...``
            to express the property. Receives ``arg_names`` as the
            generated arguments.
        arg_names: Comma-separated argument names matched 1:1 with the
            ``strategy_call`` shape. Default ``"x"`` for a single arg.
        strategy_source: Optional helper Python (e.g., custom strategy
            definitions). Inserted before the ``@given`` decorator.
        strategy_call: A SymPy-strategies expression (default
            ``st.integers()``). Must use the ``st`` alias.
        n_examples: How many random inputs Hypothesis tries before
            calling the property held. Bounded ``[1, 5000]``.
        timeout_sec: Wall-clock budget. Bounded ``[1, MAX_TIMEOUT_SEC]``.

    Returns:
        Dict with keys: ``status`` (one of unavailable / parse_error /
        held / refuted / unhealthy / timed_out), ``verified`` (bool;
        only meaningful for held/refuted), ``counterexample`` /
        ``n_examples`` / ``error`` as relevant.
    """
    timeout_sec = max(1, min(MAX_TIMEOUT_SEC, int(timeout_sec)))
    n_examples = max(1, min(5000, int(n_examples)))

    runner = _RUNNER_TEMPLATE.format(
        function_source=function_source,
        strategy_source=strategy_source,
        strategy_call=strategy_call,
        arg_names=arg_names,
        property_body=property_body,
        n_examples=n_examples,
    )

    with tempfile.TemporaryDirectory(prefix="hypcheck-") as td:
        runner_path = Path(td) / "runner.py"
        runner_path.write_text(runner, encoding="utf-8")
        try:
            result = subprocess.run(
                [sys.executable, str(runner_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                cwd=td,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
        except subprocess.TimeoutExpired:
            return {
                "status": "timed_out",
                "verified": False,
                "error": f"wall-clock {timeout_sec}s exceeded",
            }
        out = result.stdout.strip().splitlines()
        if not out:
            return {
                "status": "parse_error",
                "verified": False,
                "error": result.stderr.strip()[:2000] or "no output from runner",
            }
        try:
            verdict: dict[str, Any] = json.loads(out[-1])
        except json.JSONDecodeError:
            return {
                "status": "parse_error",
                "verified": False,
                "error": "runner emitted non-JSON",
            }
        return verdict


def main() -> None:  # pragma: no cover
    """FastMCP stdio entrypoint."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        sys.stderr.write("mcp.server.fastmcp not available; cannot start server\n")
        return

    server = FastMCP("hypothesis_check")

    @server.tool(name="hypothesis_check")
    def check(
        function_source: str,
        property_body: str,
        arg_names: str = "x",
        strategy_source: str = "",
        strategy_call: str = "st.integers()",
        n_examples: int = DEFAULT_N_EXAMPLES,
        timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        return hypothesis_check(
            function_source=function_source,
            property_body=property_body,
            arg_names=arg_names,
            strategy_source=strategy_source,
            strategy_call=strategy_call,
            n_examples=n_examples,
            timeout_sec=timeout_sec,
        )

    server.run()


if __name__ == "__main__":
    main()
