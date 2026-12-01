"""Real-path Execution Fabric smokes (EXEC-05/08/09).

These make REAL calls through the live LiteLLM proxy (no mocks) to prove a tier
is actually serving, and prove that the enforced guards refuse on the real
dispatch path BEFORE any wire/spend. Representatives are derived from the live
EX-A serving catalog, not a hardcoded list.

Skip policy (matches the lab's other real-boundary tests):
  * everything skips when the proxy is down or LAB_LITELLM_KEY is unset;
  * the GPU-heavy engines (llama-swap / SGLang cold-load a llama.cpp / SGLang
    process on the 12 GB card) only run under LAB_EXEC_FABRIC_GPU=1 so a normal
    CI/unit pass never OOMs the box. When that flag is off they are reported as
    a NAMED PENDING skip, not silently dropped.

The direct-Ollama tier-0 path and the policy-refusal proofs run whenever the
proxy is up (no GPU cold-load needed for a small already-servable model).
"""

from __future__ import annotations

import os

import httpx
import pytest

from lab.core.settings import get_settings
from lab.platform.litellm_client import lab_completion
from lab.platform.route_policy import RoutePolicyViolation, WorkloadContext
from lab.platform.serving_catalog import get_serving_catalog

pytestmark = pytest.mark.integration


def _litellm_up() -> bool:
    try:
        r = httpx.get(get_settings().litellm_url.rstrip("/") + "/health/liveliness", timeout=1.5)
        return r.status_code < 500
    except Exception:
        return False


_HAVE_PROXY = _litellm_up() and bool(os.environ.get("LAB_LITELLM_KEY"))
_SKIP = pytest.mark.skipif(not _HAVE_PROXY, reason="LiteLLM down or LAB_LITELLM_KEY unset")
_GPU = pytest.mark.skipif(
    os.environ.get("LAB_EXEC_FABRIC_GPU") != "1",
    reason="PENDING: GPU cold-load engine — set LAB_EXEC_FABRIC_GPU=1 to certify (avoids OOM)",
)

_PONG = [{"role": "user", "content": "Reply with exactly the word PONG and nothing else."}]


def _first_ollama_local() -> str:
    """A small direct-Ollama tier-0 alias from the live catalog."""
    cat = get_serving_catalog()
    prefer = ["llama3.1-8b-q4", "qwen3-4b", "qwen3-8b", "qwen2.5-7b-instruct"]
    for name in prefer:
        r = cat.get(name)
        if r is not None and r.engine == "ollama" and r.tier == 0:
            return name
    ollama0 = [n for n in cat.by_engine("ollama") if cat.routes[n].tier == 0]
    if not ollama0:
        pytest.skip("no direct-Ollama tier-0 route in the live catalog")
    return ollama0[0]


@_SKIP
def test_direct_ollama_tier0_real_call() -> None:
    """A real completion reaches the direct-Ollama tier-0 engine through the
    live proxy and the enforced chokepoint (reserve/finalize + guards)."""
    model = _first_ollama_local()
    data = lab_completion(
        model=model,
        messages=_PONG,
        actor="exec-fabric-cert",
        max_tokens=8,
        workload=WorkloadContext(actor="exec-fabric-cert", local_only=True),
    )
    content = data["choices"][0]["message"]["content"]
    assert "PONG" in content.upper()


@_SKIP
def test_private_workload_refuses_cloud_on_real_path() -> None:
    """EXEC-06 on the real path: a local-only workload routed at a cloud alias is
    refused BEFORE any wire/spend."""
    cat = get_serving_catalog()
    cloud = cat.by_tier(1)
    if not cloud:
        pytest.skip("no tier-1 cloud route in catalog")
    with pytest.raises(RoutePolicyViolation) as ei:
        lab_completion(
            model=cloud[0],
            messages=_PONG,
            actor="finance-real",
            max_tokens=8,
            workload=WorkloadContext(actor="finance-real", local_only=True),
        )
    assert ei.value.code == "local_only_violation"


@_SKIP
def test_certified_traffic_refuses_sglang_on_real_path() -> None:
    """EXEC-04 on the real path: certified traffic to the unvalidated SGLang lane
    is refused BEFORE any wire/spend (ADR-015)."""
    cat = get_serving_catalog()
    sglang = cat.by_engine("sglang")
    if not sglang:
        pytest.skip("no SGLang route in catalog")
    with pytest.raises(RoutePolicyViolation) as ei:
        lab_completion(
            model=sglang[0],
            messages=_PONG,
            actor="cert-real",
            max_tokens=8,
            workload=WorkloadContext(actor="cert-real", certified=True),
        )
    assert ei.value.code == "uncertified_traffic"


@_SKIP
@_GPU
def test_llama_swap_engine_real_call() -> None:
    """A real completion reaches a llama-swap (llama.cpp) tier-0 engine. GPU
    cold-load — gated behind LAB_EXEC_FABRIC_GPU=1."""
    cat = get_serving_catalog()
    lanes = [n for n in cat.by_engine("llama-swap") if cat.routes[n].tier == 0]
    if not lanes:
        pytest.skip("no llama-swap route in catalog")
    data = lab_completion(model=lanes[0], messages=_PONG, actor="exec-fabric-cert", max_tokens=8)
    assert data["choices"][0]["message"]["content"]


@_SKIP
@_GPU
def test_sglang_engine_real_call_noncertified() -> None:
    """A real NON-certified completion reaches the SGLang engine. GPU cold-load —
    gated behind LAB_EXEC_FABRIC_GPU=1. (Certified traffic here is refused, see
    the policy test above.)"""
    cat = get_serving_catalog()
    sglang = cat.by_engine("sglang")
    if not sglang:
        pytest.skip("no SGLang route in catalog")
    data = lab_completion(model=sglang[0], messages=_PONG, actor="exec-fabric-cert", max_tokens=8)
    assert data["choices"][0]["message"]["content"]
