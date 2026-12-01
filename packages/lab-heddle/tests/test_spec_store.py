"""File-backed agent-spec store: round-trip, validation, default resolution.

Fully offline — no Postgres/Valkey. Each test points ``HEDDLE_AGENTS_PATH`` at a
``tmp_path`` dir, and registry-touching tests use unique names + unregister on
teardown so the process-wide :mod:`lab.heddle.runs.registry` never leaks across tests.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from lab.heddle.runs import registry, spec_store
from lab.heddle.runs.worker import DEFAULT_MODEL, AgentSpec


@pytest.fixture
def agents_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    d = tmp_path / "agents"
    d.mkdir()
    monkeypatch.setenv("HEDDLE_AGENTS_PATH", str(d))
    return d


@pytest.fixture
def reg_name() -> Iterator[str]:
    name = "store-test-agent"
    yield name
    with contextlib.suppress(KeyError):
        registry.unregister(name)


# --------------------------------------------------------------------------- #
# AgentSpec.to_dict / from_dict
# --------------------------------------------------------------------------- #


def test_to_dict_from_dict_round_trip() -> None:
    spec = AgentSpec(
        name="rt",
        system_prompt="hello",
        tools=("shell_exec", "read_file"),
        model_id="qwen3-4b",
        confirm_tools=("shell_exec",),
        max_turns=12,
    )
    data = spec.to_dict()
    # tuples serialize as lists
    assert data["tools"] == ["shell_exec", "read_file"]
    assert data["confirm_tools"] == ["shell_exec"]
    assert data["max_turns"] == 12
    assert AgentSpec.from_dict(data) == spec


def test_from_dict_defaults_and_max_turns_none() -> None:
    spec = AgentSpec.from_dict({"name": "m", "system_prompt": "p"})
    assert spec.tools == ()
    assert spec.confirm_tools == ()
    assert spec.model_id == DEFAULT_MODEL
    assert spec.max_turns is None


def test_from_dict_rejects_unknown_keys() -> None:
    with pytest.raises(ValueError, match="unknown AgentSpec field"):
        AgentSpec.from_dict({"name": "x", "system_prompt": "p", "bogus": 1})


# --------------------------------------------------------------------------- #
# save / discover round-trip
# --------------------------------------------------------------------------- #


def test_save_then_discover_round_trip(agents_dir: Path) -> None:
    spec = AgentSpec(name="researcher", system_prompt="be careful", tools=("read_file",))
    path = spec_store.save(spec, version="2", default=True)
    assert path == agents_dir / "researcher@2.json"

    loaded = spec_store.discover()
    assert len(loaded) == 1
    ls = loaded[0]
    assert ls.spec == spec
    assert ls.version == "2"
    assert ls.default is True
    assert ls.path == path
    # file is pretty-printed JSON with the version + default sidecar keys
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["version"] == "2"
    assert on_disk["default"] is True
    assert on_disk["max_turns"] is None


def test_save_refuses_overwrite_without_flag(agents_dir: Path) -> None:
    spec = AgentSpec(name="dup", system_prompt="p")
    spec_store.save(spec, version="1", default=True)
    with pytest.raises(FileExistsError):
        spec_store.save(spec, version="1", default=True)
    # overwrite=True succeeds
    spec_store.save(spec, version="1", default=False, overwrite=True)


def test_agent_dirs_env_split(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    monkeypatch.setenv("HEDDLE_AGENTS_PATH", f"{a}:{b}")
    assert spec_store.agent_dirs() == [a, b]
    monkeypatch.delenv("HEDDLE_AGENTS_PATH", raising=False)
    monkeypatch.setenv("HEDDLE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert spec_store.agent_dirs() == [tmp_path / "cfg" / "agents"]


# --------------------------------------------------------------------------- #
# Validation — mismatch, traversal, corrupt JSON never crash discovery
# --------------------------------------------------------------------------- #


def test_name_mismatch_is_skipped_and_recorded(agents_dir: Path) -> None:
    (agents_dir / "claimed@1.json").write_text(
        json.dumps({"name": "actual", "version": "1", "system_prompt": "p"}),
        encoding="utf-8",
    )
    assert spec_store.discover() == []
    errs = spec_store.last_errors()
    assert len(errs) == 1
    assert "does not match filename name" in errs[0].error


def test_version_mismatch_is_skipped(agents_dir: Path) -> None:
    (agents_dir / "v@1.json").write_text(
        json.dumps({"name": "v", "version": "9", "system_prompt": "p"}),
        encoding="utf-8",
    )
    assert spec_store.discover() == []
    assert "does not match filename version" in spec_store.last_errors()[0].error


def test_corrupt_json_is_skipped_and_recorded(agents_dir: Path) -> None:
    (agents_dir / "broken@1.json").write_text("{not valid json", encoding="utf-8")
    good = AgentSpec(name="good", system_prompt="p")
    spec_store.save(good, version="1", default=True)
    loaded = spec_store.discover()  # the good one survives the bad one
    assert [ls.spec.name for ls in loaded] == ["good"]
    assert any(e.path.name == "broken@1.json" for e in spec_store.last_errors())


def test_traversal_names_rejected() -> None:
    with pytest.raises(ValueError, match="invalid name"):
        spec_store.save(AgentSpec(name="../evil", system_prompt="p"), version="1", default=True)
    with pytest.raises(ValueError, match="invalid version"):
        spec_store.save(AgentSpec(name="ok", system_prompt="p"), version="../1", default=True)


def test_bad_filename_shape_skipped(agents_dir: Path) -> None:
    (agents_dir / "noatsign.json").write_text(
        json.dumps({"name": "noatsign", "system_prompt": "p"}), encoding="utf-8"
    )
    assert spec_store.discover() == []
    assert "<name>@<version>" in spec_store.last_errors()[0].error


# --------------------------------------------------------------------------- #
# load_into_registry — default resolution
# --------------------------------------------------------------------------- #


def test_load_into_registry_round_trip(agents_dir: Path, reg_name: str) -> None:
    spec = AgentSpec(name=reg_name, system_prompt="v1", tools=("read_file",), max_turns=5)
    spec_store.save(spec, version="1", default=True)
    n = spec_store.load_into_registry()
    assert n == 1
    got = registry.get(reg_name)
    assert got == spec
    assert got.max_turns == 5
    # idempotent — second call re-registers cleanly, same count
    assert spec_store.load_into_registry() == 1


def test_highest_version_claiming_default_wins(agents_dir: Path, reg_name: str) -> None:
    spec_store.save(AgentSpec(name=reg_name, system_prompt="v1"), version="1", default=True)
    spec_store.save(AgentSpec(name=reg_name, system_prompt="v2"), version="2", default=True)
    spec_store.save(AgentSpec(name=reg_name, system_prompt="v10"), version="10", default=True)
    spec_store.load_into_registry()
    # numeric-aware: 10 > 2 > 1 among the claimers
    assert registry.get(reg_name).system_prompt == "v10"
    assert registry.resolve(reg_name).version == "10"


def test_none_claiming_default_uses_registry_first_registered(
    agents_dir: Path, reg_name: str
) -> None:
    spec_store.save(AgentSpec(name=reg_name, system_prompt="v2"), version="2", default=False)
    spec_store.save(AgentSpec(name=reg_name, system_prompt="v5"), version="5", default=False)
    spec_store.load_into_registry()
    # registered ascending, none claims default → first-registered (lowest) serves
    assert registry.resolve(reg_name).version == "2"


# --------------------------------------------------------------------------- #
# delete / set_default
# --------------------------------------------------------------------------- #


def test_delete_specific_and_all_versions(agents_dir: Path) -> None:
    spec = AgentSpec(name="d", system_prompt="p")
    spec_store.save(spec, version="1", default=True)
    spec_store.save(spec, version="2", default=False)
    removed = spec_store.delete("d", version="1")
    assert [p.name for p in removed] == ["d@1.json"]
    assert {ls.version for ls in spec_store.discover()} == {"2"}
    removed_all = spec_store.delete("d")
    assert [p.name for p in removed_all] == ["d@2.json"]
    assert spec_store.discover() == []


def test_delete_missing_returns_empty(agents_dir: Path) -> None:
    # A built-in / unknown name has no file → nothing removed (never raises).
    assert spec_store.delete("echo") == []


def test_set_default_rewrites_flags(agents_dir: Path) -> None:
    spec = AgentSpec(name="sd", system_prompt="p")
    spec_store.save(spec, version="1", default=True)
    spec_store.save(spec, version="2", default=False)
    rewritten = spec_store.set_default("sd", "2")
    assert len(rewritten) == 2  # both flags flipped
    by_version = {ls.version: ls.default for ls in spec_store.discover()}
    assert by_version == {"1": False, "2": True}


def test_set_default_unknown_version_raises(agents_dir: Path) -> None:
    spec_store.save(AgentSpec(name="sd2", system_prompt="p"), version="1", default=True)
    with pytest.raises(ValueError, match="no file-backed sd2@9"):
        spec_store.set_default("sd2", "9")
