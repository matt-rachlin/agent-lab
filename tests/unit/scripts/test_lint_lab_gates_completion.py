"""The `completion` gate in scripts/lint_lab_gates.py (CDX-04).

Verifies the gate (a) catches a raw ``/v1/chat/completions`` POST even when the
URL is built into a variable first (the active judge client pattern), and
(b) now applies to the ``*_perturbed_twin.py`` drivers via its path pattern.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
_SPEC = importlib.util.spec_from_file_location(
    "lint_lab_gates", REPO_ROOT / "scripts" / "lint_lab_gates.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
lint = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = lint
_SPEC.loader.exec_module(lint)


def _completion_errors(src: str) -> list[str]:
    tree = ast.parse(src)
    return lint._check_completion(tree, src, Path("x.py"))


def test_flags_variable_built_url() -> None:
    """The judge pattern: URL assigned to a var, then httpx.post(url, ...)."""
    src = (
        "import httpx\n"
        "def call(settings, key, body, headers, timeout):\n"
        "    url = settings.litellm_url.rstrip('/') + '/v1/chat/completions'\n"
        "    return httpx.post(url, json=body, headers=headers, timeout=timeout)\n"
    )
    errs = _completion_errors(src)
    assert errs, "variable-built chat-completions URL must be flagged"
    assert "246" not in errs[0]  # sanity: line number is from this src, not judge.py


def test_flags_fstring_url() -> None:
    src = "import httpx\nhttpx.post(f'{BASE}/v1/chat/completions', json={})\n"
    assert _completion_errors(src)


def test_flags_concat_url() -> None:
    src = "c.post(url.rstrip('/') + '/v1/chat/completions', json={})\n"
    assert _completion_errors(src)


def test_clean_module_passes() -> None:
    """Routing via lab_completion (no raw .post to the chat path) is clean."""
    src = (
        "from lab.platform.litellm_client import lab_completion\n"
        "def call(model, msgs):\n"
        "    return lab_completion(model=model, messages=msgs)\n"
    )
    assert _completion_errors(src) == []


def test_unrelated_post_not_flagged() -> None:
    src = "client.post('https://example.com/api/v1/thing', json={})\n"
    assert _completion_errors(src) == []


def test_path_pattern_covers_perturbed_twins() -> None:
    assert lint._gate_applies("completion", "scripts/bfcl_perturbed_twin.py") is True
    assert lint._gate_applies("completion", "scripts/gui_perturbed_twin.py") is True
    # still covers exp/build scripts + lab-* package modules
    assert lint._gate_applies("completion", "scripts/exp042_foo.py") is True
    assert lint._gate_applies("completion", "packages/lab-eval/src/lab/eval/judge.py") is True
