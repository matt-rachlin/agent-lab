"""The sweep-runner stub-factory helper must fail at BUILD, not mid-run
(Codex batch 6).

The analyst / maintainer / comms / ops stages were originally stubbed via
``_stub_factory``; they are now real body adapters (see
``test_composition_cell_body_stages.py``). This file keeps the contract on the
``_stub_factory`` helper itself — the mechanism a *future* un-wired stage would
use — and asserts the four formerly-stubbed stages now build real stages.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from lab.sweep.runner.composition_cell import STAGE_REGISTRY, _stub_factory


def _fake_cell() -> Any:
    config = SimpleNamespace(extra={}, scaffold="composition_pipeline")
    return SimpleNamespace(
        run_id="r1",
        experiment_slug="exp-test",
        model_litellm_id="qwen3-4b-ft-toolcall-q4-latest",
        seed=0,
        config=config,
        task_slug="t1",
        task_payload={"input": ""},
    )


@pytest.mark.parametrize("name", ["analyst", "maintainer", "comms", "ops"])
def test_formerly_stubbed_stages_build_real_stages(name: str) -> None:
    """analyst/maintainer/comms/ops are wired now — building the stage must NOT
    raise (the body is invoked lazily, only when the returned stage is called)."""
    stage = STAGE_REGISTRY[name](_fake_cell(), "litellm-key")
    assert callable(stage)


def test_stub_factory_still_fails_at_build() -> None:
    """The helper mechanism is retained for future un-wired stages: it must
    still raise at CONSTRUCTION (factory call), not deep in stage execution."""
    with pytest.raises(NotImplementedError, match="not usable in a sweep yet"):
        _stub_factory("some_future_stage")(MagicMock(), "litellm-key")


def test_stub_factory_direct() -> None:
    with pytest.raises(NotImplementedError, match="adapter not implemented"):
        _stub_factory("analyst")(MagicMock(), "k")
