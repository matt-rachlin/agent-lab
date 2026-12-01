"""Smoke tests for ``heddle bundle`` (ADR-079 CLI, ``lab.heddle.bundle.cli``)."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from lab.heddle.bundle import AgentSystemBundle
from lab.heddle.bundle.cli import register
from typer.testing import CliRunner

runner = CliRunner()


def _app() -> typer.Typer:
    app = typer.Typer()
    register(app)
    return app


def _declaration() -> dict[str, object]:
    return {
        "name": "assistant",
        "version": 1,
        "created_at": "2026-07-21T12:00:00Z",
        "body": {"name": "coder", "version": "0.4"},
        "model": {"default": "qwen3-coder-30b"},
    }


def test_build_seals_and_writes(tmp_path: Path) -> None:
    decl = tmp_path / "decl.json"
    decl.write_text(json.dumps(_declaration()), encoding="utf-8")
    out = tmp_path / "bundle.json"

    result = runner.invoke(_app(), ["bundle", "build", str(decl), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert "digest: sha256:" in result.output

    # The written manifest re-loads and digest-verifies.
    reloaded = AgentSystemBundle.from_file(out)
    assert reloaded.name == "assistant"


def test_digest_and_validate_roundtrip(tmp_path: Path) -> None:
    bundle = AgentSystemBundle.declare(**_declaration())
    path = bundle.to_file(tmp_path / "b.json")

    digest_res = runner.invoke(_app(), ["bundle", "digest", str(path)])
    assert digest_res.exit_code == 0
    assert digest_res.output.strip() == bundle.digest

    val_res = runner.invoke(_app(), ["bundle", "validate", str(path)])
    assert val_res.exit_code == 0
    assert "OK  assistant v1" in val_res.output
    assert "blocker(s)" in val_res.output  # uncertified → has deployability blockers


def test_validate_rejects_tampered_manifest(tmp_path: Path) -> None:
    bundle = AgentSystemBundle.declare(**_declaration())
    doc = json.loads(bundle.to_json())
    doc["name"] = "evil-twin"  # digest no longer matches
    tampered = tmp_path / "tampered.json"
    tampered.write_text(json.dumps(doc), encoding="utf-8")

    result = runner.invoke(_app(), ["bundle", "validate", str(tampered)])
    assert result.exit_code == 2
    assert "modified after sealing" in result.output


def test_show_summarizes(tmp_path: Path) -> None:
    bundle = AgentSystemBundle.declare(**_declaration())
    path = bundle.to_file(tmp_path / "b.json")
    result = runner.invoke(_app(), ["bundle", "show", str(path)])
    assert result.exit_code == 0
    assert "body      : coder (0.4)" in result.output
    assert "certified : no" in result.output


# --------------------------------------------------------------------------- #
# Lifecycle registry commands (register / promote / status / ls)
# --------------------------------------------------------------------------- #


def _deployable_declaration() -> dict[str, object]:
    return {
        **_declaration(),
        "certificate": {
            "scoreboard_row": "row-1",
            "trust_level": "verified",
            "eval_suite": "swe-bench-verified",
            "verdict": "deployable",
            "real_drive": "F-101",
        },
        "container": {"spec": "conf/agents/coder.yaml", "image_digest": "sha256:" + "c" * 64},
    }


def _write_bundle(tmp_path: Path, decl: dict[str, object]) -> Path:
    bundle = AgentSystemBundle.declare(**decl)
    return bundle.to_file(tmp_path / "bundle.json")


def test_register_and_status(tmp_path: Path) -> None:
    path = _write_bundle(tmp_path, _declaration())
    root = str(tmp_path / "reg")

    reg = runner.invoke(_app(), ["bundle", "register", str(path), "--root", root])
    assert reg.exit_code == 0
    assert reg.output.startswith("declared")

    status = runner.invoke(_app(), ["bundle", "status", str(path), "--root", root])
    assert status.exit_code == 0
    assert "→ declared" in status.output


def test_promote_deploy_is_refused_when_not_deployable(tmp_path: Path) -> None:
    path = _write_bundle(tmp_path, _declaration())  # uncertified
    root = str(tmp_path / "reg")
    # certify is refused first (no certificate)…
    certify = runner.invoke(
        _app(), ["bundle", "promote", str(path), "--to", "certified", "--root", root]
    )
    assert certify.exit_code == 3
    assert "no evaluation certificate" in certify.output


def test_full_lifecycle_via_cli(tmp_path: Path) -> None:
    path = _write_bundle(tmp_path, _deployable_declaration())
    root = str(tmp_path / "reg")

    assert (
        runner.invoke(
            _app(), ["bundle", "promote", str(path), "--to", "certified", "--root", root]
        ).exit_code
        == 0
    )
    deployed = runner.invoke(
        _app(), ["bundle", "promote", str(path), "--to", "deployed", "--root", root]
    )
    assert deployed.exit_code == 0
    assert deployed.output.startswith("deployed")

    ls = runner.invoke(_app(), ["bundle", "ls", "--root", root])
    assert "deployed" in ls.output
    assert "personal-assistant" not in ls.output  # sanity: our decl name is 'assistant'
    assert "assistant" in ls.output
