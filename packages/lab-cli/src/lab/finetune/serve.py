"""Make a trained GGUF adapter a servable model: Ollama → LiteLLM route.

The serving half of the pipeline, generalized from
``/data/lab/ft/post_train_setup.py``. Given the exported GGUF it:

1. Builds an Ollama ``Modelfile`` that reuses the **base** tag's ``TEMPLATE`` +
   ``PARAMETER`` lines (Ollama ignores GGUF-embedded Jinja — the documented
   failure mode that broke EXP-013's first export), swapping only ``FROM``.
2. ``ollama create`` the model.
3. UPSERTs a ``model_name`` route into ``conf/serving/litellm-config.yaml`` if
   absent (LiteLLM ``model_name`` == registry ``litellm_id`` == ollama tag with
   ``:`` → ``-``).
4. Runs a tool-call smoke through the LiteLLM route (EXP-013 kill criterion: a
   template-broken export returns no structured ``tool_calls``).

The pure builders (:func:`build_modelfile`, :func:`build_litellm_route`,
:func:`upsert_litellm_route`) are separated from the side-effecting shell/HTTP
steps so the byte-exact outputs are unit-tested without Ollama/LiteLLM running.
"""

from __future__ import annotations

import json
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from lab.finetune.config import FinetuneConfig

__all__ = [
    "build_litellm_route",
    "build_modelfile",
    "ollama_create",
    "toolcall_smoke",
    "upsert_litellm_route",
]


def build_modelfile(gguf_path: Path, base_modelfile: str, license_note: str = "") -> str:
    """Assemble a Modelfile: ``FROM <gguf>`` + the base's TEMPLATE + PARAMETERs.

    ``base_modelfile`` is the output of ``ollama show <base_tag> --modelfile``.
    Raises if it carries no ``TEMPLATE`` block (a base without a usable template
    would produce a silently-broken chat model).
    """
    m = re.search(r'(TEMPLATE """.*?"""\n)', base_modelfile, re.DOTALL)
    if not m:
        raise ValueError("base modelfile has no TEMPLATE block — cannot build a chat Modelfile")
    params = "\n".join(ln for ln in base_modelfile.splitlines() if ln.startswith("PARAMETER"))
    out = f"FROM {gguf_path}\n{m.group(1)}{params}\n"
    if license_note.strip():
        out += f'LICENSE """\n{license_note.strip()}\n"""\n'
    return out


def build_litellm_route(cfg: FinetuneConfig) -> str:
    """The YAML block for this fine-tune's LiteLLM route (``model_name`` == id)."""
    return (
        f"  - model_name: {cfg.litellm_id}\n"
        f"    litellm_params:\n"
        f"      model: ollama_chat/{cfg.ollama_tag}\n"
        f"      api_base: {cfg.ollama_api_base}\n"
        f"      keep_alive: 5m\n"
    )


def upsert_litellm_route(config_text: str, cfg: FinetuneConfig) -> tuple[str, bool]:
    """Return ``(new_config_text, changed)`` with this fine-tune's route present.

    Idempotent: if a ``model_name: <litellm_id>`` line already exists the text is
    returned unchanged. Otherwise the route is inserted immediately before the
    ``litellm_settings:`` block (the anchor post_train_setup used), or appended if
    that anchor is absent.
    """
    if f"model_name: {cfg.litellm_id}\n" in config_text:
        return config_text, False
    route = build_litellm_route(cfg) + "\n"
    if "litellm_settings:" in config_text:
        new = config_text.replace("litellm_settings:", route + "litellm_settings:", 1)
    else:
        new = config_text.rstrip() + "\n\n" + route
    return new, True


def _run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def ollama_create(cfg: FinetuneConfig, gguf_path: Path, modelfile_path: Path) -> None:
    """Write the Modelfile (reusing the base tag's template) + ``ollama create``.

    Shells out to ``ollama show <base> --modelfile`` for the template, then
    ``ollama create <ollama_model> -f <modelfile>``. Raises on failure.
    """
    base = _run(["ollama", "show", cfg.base_ollama_tag, "--modelfile"])
    modelfile = build_modelfile(gguf_path, base.stdout, cfg.license_note)
    modelfile_path.parent.mkdir(parents=True, exist_ok=True)
    modelfile_path.write_text(modelfile, encoding="utf-8")
    _run(["ollama", "create", cfg.ollama_model, "-f", str(modelfile_path)])


def toolcall_smoke(
    litellm_id: str,
    *,
    litellm_url: str,
    api_key: str,
    require_tool_call: bool = True,
    timeout: int = 300,
) -> int:
    """One tool-call request through the LiteLLM route; return #structured calls.

    Raises if ``require_tool_call`` and the route returns no ``tool_calls`` — the
    EXP-013 kill criterion for a template-broken GGUF export.
    """
    tool = {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get current weather for a city",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "required": ["city"],
            },
        },
    }
    body = json.dumps(
        {
            "model": litellm_id,
            "messages": [
                {"role": "user", "content": "What is the weather in Paris? Use the tool."}
            ],
            "tools": [tool],
            "temperature": 0,
            "max_tokens": 512,
        }
    ).encode()
    req = urllib.request.Request(  # noqa: S310 — fixed http LiteLLM URL, not user scheme
        litellm_url.rstrip("/") + "/v1/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        resp: dict[str, Any] = json.load(r)
    calls = resp["choices"][0]["message"].get("tool_calls") or []
    if require_tool_call and not calls:
        raise RuntimeError(
            f"{litellm_id}: no structured tool_calls — template-broken export "
            "(EXP-013 kill criterion)"
        )
    return len(calls)
