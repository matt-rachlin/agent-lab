"""media_generator body — tool registration + ADR-039 compliance (Phase 4).

CPU-only, no GPU, no subprocess: the seven tools are wired to a fake backend so
the whole surface is exercised without loading a model. Also pins the ADR-039
guarantees for this body: the CONTAINER_SPEC marker is declared, the spec file
loads, and the body is registered NONE in the verification registry (it emits
pixels, not graded claims).
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

from lab.bodies._verification_registry import BODY_VERIFICATION
from lab.bodies.media_generator import build_tools
from lab.bodies.media_generator.tools import (
    UdsServiceBackend,
    WorkerSubprocessBackend,
    select_backend,
)
from lab.platform.body_metadata import BodyVerification


def _repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "conf" / "agents").is_dir():
            return parent
    raise RuntimeError("repo root not found")


class _FakeBackend:
    """Records every op call and returns a canned result."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def _record(self, op: str, kw: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, kw))
        return {"op": op, "artifact_shas": ["a" * 64]}

    def generate(self, **kw: Any) -> dict[str, Any]:
        return self._record("generate", kw)

    def edit(self, **kw: Any) -> dict[str, Any]:
        return self._record("edit", kw)

    def upscale(self, **kw: Any) -> dict[str, Any]:
        return self._record("upscale", kw)

    def cutout(self, **kw: Any) -> dict[str, Any]:
        return self._record("cutout", kw)

    def score(self, **kw: Any) -> dict[str, Any]:
        return self._record("score", kw)

    def critique(self, **kw: Any) -> dict[str, Any]:
        return self._record("critique", kw)

    def refine(self, **kw: Any) -> dict[str, Any]:
        return self._record("refine", kw)


def test_build_tools_exposes_the_seven_typed_tools() -> None:
    tools = build_tools(_FakeBackend())
    names = {t.name for t in tools}
    assert names == {
        "generate_image",
        "edit_image",
        "critique_image",
        "score_image",
        "upscale",
        "cutout",
        "refine",
    }


def test_tool_side_effects_match_the_write_read_split() -> None:
    by_name = {t.name: t for t in build_tools(_FakeBackend())}
    # Emitters of persisted artifacts are write_local; analysis tools are read.
    assert by_name["generate_image"].side_effect == "write_local"
    assert by_name["edit_image"].side_effect == "write_local"
    assert by_name["upscale"].side_effect == "write_local"
    assert by_name["cutout"].side_effect == "write_local"
    assert by_name["refine"].side_effect == "write_local"
    assert by_name["critique_image"].side_effect == "read"
    assert by_name["score_image"].side_effect == "read"


def test_every_tool_declares_a_valid_json_schema() -> None:
    for tool in build_tools(_FakeBackend()):
        schema = tool.parameters
        assert schema["type"] == "object"
        assert "properties" in schema
        assert isinstance(schema.get("required", []), list)


def test_tool_impls_route_to_the_backend() -> None:
    backend = _FakeBackend()
    by_name = {t.name: t for t in build_tools(backend)}

    out = by_name["generate_image"].impl(prompt="a red cube on a blue sphere")
    assert isinstance(out, dict)
    assert out["artifact_shas"] == ["a" * 64]
    by_name["critique_image"].impl(image="b" * 64, prompt="a red cube")
    by_name["refine"].impl(prompt="a red cube", budget=2)

    ops = [op for op, _ in backend.calls]
    assert ops == ["generate", "critique", "refine"]
    # kwargs propagate through untouched.
    assert backend.calls[0][1]["prompt"] == "a red cube on a blue sphere"
    assert backend.calls[2][1]["budget"] == 2


def test_adr039_container_spec_marker_declared_and_loads() -> None:
    from lab.bodies.media_generator import body as body_mod

    body_src = Path(inspect.getsourcefile(body_mod) or "")
    text = body_src.read_text(encoding="utf-8")
    assert "# CONTAINER_SPEC: conf/agents/diffusion-tools.yaml" in text

    from lab.platform.container_spec import load_spec

    spec = load_spec(_repo_root() / "conf" / "agents" / "diffusion-tools.yaml")
    assert spec.name == "diffusion-tools"
    # The defining decision: the container gets the tool surface, NOT the GPU —
    # no CDI GPU device is mounted, and egress is contained on an internal net.
    assert spec.network_default == "deny"
    assert spec.podman_network == "lab-egress-internal"
    assert spec.env.get("LAB_MEDIA_BACKEND") == "uds"
    # No crown-jewel PG creds — the scoped least-privilege role only.
    assert "lab_agent_runtime@" in spec.env.get("LAB_PG_DSN", "")


def test_media_generator_registered_none_posture() -> None:
    meta = BODY_VERIFICATION.get("media_generator")
    assert meta is not None
    assert meta.verification is BodyVerification.NONE
    assert meta.verification_rationale  # NONE requires a rationale (ADR-014 §2)


def test_select_backend_defaults_to_subprocess(monkeypatch: Any) -> None:
    monkeypatch.delenv("LAB_MEDIA_BACKEND", raising=False)
    assert isinstance(select_backend(), WorkerSubprocessBackend)
    monkeypatch.setenv("LAB_MEDIA_BACKEND", "uds")
    assert isinstance(select_backend(), UdsServiceBackend)
