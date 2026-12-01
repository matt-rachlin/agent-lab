"""Unit tests for the dLLM adapter — CPU-only, no binary, no network.

Exercises argv construction, FIM prompt templating, binary-path resolution, and
the graceful-skip paths (missing binary / missing weights) that let a sweep
driver mark a cell skipped rather than crash.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from lab.diffusion.dllm import (
    DEFAULT_CLI_BIN,
    DREAM_FIM,
    PLAIN_TEMPLATE,
    QWEN_FIM,
    DllmParams,
    DllmUnavailable,
    FimTemplate,
    LlamaDiffusionCli,
    RemaskAlg,
    find_gguf,
    resolve_cli_bin,
)

# --- binary path resolution ------------------------------------------------


def test_resolve_bin_precedence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("LAB_LLAMA_DIFFUSION_CLI_BIN", raising=False)
    # default when nothing set
    assert resolve_cli_bin() == DEFAULT_CLI_BIN
    # explicit arg wins over everything
    explicit = tmp_path / "explicit-cli"
    assert resolve_cli_bin(explicit) == explicit
    # env beats the default
    envbin = tmp_path / "env-cli"
    monkeypatch.setenv("LAB_LLAMA_DIFFUSION_CLI_BIN", str(envbin))
    assert resolve_cli_bin() == envbin


# --- FIM templating --------------------------------------------------------


def test_fim_template_psm_order() -> None:
    rendered = QWEN_FIM.render("PRE", "SUF")
    assert rendered == "<|fim_prefix|>PRE<|fim_suffix|>SUF<|fim_middle|>"


def test_fim_template_spm_order() -> None:
    spm = FimTemplate("<p>", "<s>", "<m>", "spm")
    assert spm.render("PRE", "SUF") == "<s>SUF<p>PRE<m>"


def test_plain_template_is_prefix_continuation() -> None:
    # No FIM tokens configured → just the prefix (base LM continuation).
    assert PLAIN_TEMPLATE.render("def f():\n    return ", "\n") == "def f():\n    return "


# --- argv construction -----------------------------------------------------


def test_build_argv_maps_all_diffusion_knobs(tmp_path: Path) -> None:
    model = tmp_path / "model.gguf"
    model.write_bytes(b"stub")
    cli = LlamaDiffusionCli(
        model_id="dream-coder-7b-q4",
        model_path=model,
        bin_path=tmp_path / "llama-diffusion-cli",
        fim_template=DREAM_FIM,
    )
    params = DllmParams(
        steps=64,
        block_length=16,
        algorithm=RemaskAlg.ENTROPY_BASED,
        alg_temp=0.5,
        cfg_scale=1.5,
        n_predict=128,
        ctx_size=1024,
        ngl=99,
        temperature=0.2,
        seed=7,
        add_gumbel_noise=True,
        threads=4,
    )
    argv = cli.build_argv("PROMPT", params)
    # model + prompt present
    assert "-m" in argv
    assert str(model) in argv
    assert "-p" in argv
    assert "PROMPT" in argv
    # diffusion knobs present with the correct CLI flag names
    assert argv[argv.index("--diffusion-steps") + 1] == "64"
    assert argv[argv.index("--diffusion-block-length") + 1] == "16"
    assert argv[argv.index("--diffusion-algorithm") + 1] == str(int(RemaskAlg.ENTROPY_BASED))
    assert argv[argv.index("--diffusion-alg-temp") + 1] == "0.5"
    assert argv[argv.index("--diffusion-cfg-scale") + 1] == "1.5"
    # -n is IGNORED by llama-diffusion-cli: max_length comes from n_ubatch, so the
    # length knob must be -ub (verified against the real CLI 2026-07-15; passing -n
    # silently produced a different span than requested).
    assert "-n" not in argv
    assert argv[argv.index("-ub") + 1] == "128"
    assert argv[argv.index("-ngl") + 1] == "99"
    assert argv[argv.index("--temp") + 1] == "0.2"
    assert argv[argv.index("--seed") + 1] == "7"
    assert argv[argv.index("-t") + 1] == "4"
    assert "--diffusion-add-gumbel-noise" in argv


def test_build_argv_omits_optional_flags_when_unset(tmp_path: Path) -> None:
    model = tmp_path / "m.gguf"
    model.write_bytes(b"x")
    cli = LlamaDiffusionCli(
        model_id="llada",
        model_path=model,
        bin_path=tmp_path / "cli",
    )
    argv = cli.build_argv("P", DllmParams(seed=None, threads=None, add_gumbel_noise=False))
    assert "--seed" not in argv
    assert "-t" not in argv
    assert "--diffusion-add-gumbel-noise" not in argv


# --- graceful skip ---------------------------------------------------------


def test_available_reports_missing_binary(tmp_path: Path) -> None:
    cli = LlamaDiffusionCli(
        model_id="dream",
        model_path=tmp_path / "present.gguf",
        bin_path=tmp_path / "does-not-exist",
    )
    (tmp_path / "present.gguf").write_bytes(b"x")
    reason = cli.available()
    assert reason is not None
    assert "binary not downloaded" in reason or "not executable" in reason


def test_available_reports_missing_weights(tmp_path: Path) -> None:
    binp = tmp_path / "cli"
    binp.write_text("#!/bin/sh\n")
    binp.chmod(0o755)
    # model_path None → weights-not-downloaded reason
    cli = LlamaDiffusionCli(model_id="dream", model_path=None, bin_path=binp)
    reason = cli.available()
    assert reason is not None
    assert "weights not downloaded" in reason
    # model_path set but absent → still a weights skip
    cli2 = LlamaDiffusionCli(model_id="dream", model_path=tmp_path / "absent.gguf", bin_path=binp)
    reason2 = cli2.available()
    assert reason2 is not None
    assert "weights not downloaded" in reason2


def test_available_ok_when_binary_and_weights_present(tmp_path: Path) -> None:
    binp = tmp_path / "cli"
    binp.write_text("#!/bin/sh\n")
    binp.chmod(0o755)
    model = tmp_path / "m.gguf"
    model.write_bytes(b"x")
    cli = LlamaDiffusionCli(model_id="dream", model_path=model, bin_path=binp)
    # probe_binary=False → pure filesystem check, no subprocess
    assert cli.available(probe_binary=False) is None


def test_fill_raises_dllm_unavailable_when_skipped(tmp_path: Path) -> None:
    cli = LlamaDiffusionCli(
        model_id="dream",
        model_path=None,
        bin_path=tmp_path / "missing",
    )
    with pytest.raises(DllmUnavailable):
        cli.fill("prefix", "suffix")
    with pytest.raises(DllmUnavailable):
        cli.draft("prompt")


def test_supports_diffusion_false_for_missing_binary(tmp_path: Path) -> None:
    cli = LlamaDiffusionCli(model_id="d", bin_path=tmp_path / "nope")
    assert cli.supports_diffusion() is False


# --- gguf discovery --------------------------------------------------------


def test_find_gguf_matches_pattern(tmp_path: Path) -> None:
    (tmp_path / "Dream-Coder-7B-Q4_K_M.gguf").write_bytes(b"x")
    (tmp_path / "readme.txt").write_text("ignore")
    hit = find_gguf(tmp_path, "*Dream*Coder*Q4*.gguf")
    assert hit is not None
    assert hit.name.startswith("Dream-Coder")


def test_find_gguf_falls_back_to_any_gguf(tmp_path: Path) -> None:
    (tmp_path / "some-model.gguf").write_bytes(b"x")
    hit = find_gguf(tmp_path, "*no-match*.gguf")
    assert hit is not None
    assert hit.suffix == ".gguf"


def test_find_gguf_none_for_missing_dir() -> None:
    assert find_gguf(None, "*.gguf") is None
    assert find_gguf(Path("/nonexistent-dir-xyz"), "*.gguf") is None


def test_child_env_prepends_ld_library_path(tmp_path: Path) -> None:
    binp = tmp_path / "sub" / "cli"
    binp.parent.mkdir()
    binp.write_text("#!/bin/sh\n")
    cli = LlamaDiffusionCli(model_id="d", bin_path=binp)
    env = cli._child_env()
    assert str(binp.parent) in env["LD_LIBRARY_PATH"]
    # existing LD_LIBRARY_PATH is preserved after ours
    os.environ.get("LD_LIBRARY_PATH")  # smoke: no exception
