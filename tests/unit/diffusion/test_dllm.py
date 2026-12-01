"""Unit tests for lab.diffusion.dllm — the llama-diffusion-cli adapter.

Every assertion here encodes a fact **verified against the real binary** on
2026-07-15 (upstream llama.cpp @ 66d65ec29, CUDA build). Before that run the
adapter had never executed, and its argv/parsing assumptions were wrong in ways
that produced empty or garbage fills while still "succeeding".
"""

from __future__ import annotations

from pathlib import Path

import pytest
from lab.diffusion.dllm import (
    PLAIN_TEMPLATE,
    QWEN_FIM,
    DllmParams,
    LlamaDiffusionCli,
    _extract_completion,
    truncate_fill,
)


def _engine(tmp_path: Path) -> LlamaDiffusionCli:
    gguf = tmp_path / "m.gguf"
    gguf.write_bytes(b"stub")
    return LlamaDiffusionCli(model_id="stub", model_path=gguf, bin_path=tmp_path / "cli")


# --- argv ------------------------------------------------------------------


def test_build_argv_uses_ub_not_n(tmp_path: Path) -> None:
    """-ub is the generation-length dial; -n is ignored by diffusion-cli.

    diffusion-cli.cpp does `max_length = params.n_ubatch` and masks
    [n_input, max_length), so passing -n silently does nothing.
    """
    argv = _engine(tmp_path).build_argv("p", DllmParams(max_length=64, block_length=32, steps=64))
    assert "-ub" in argv
    assert argv[argv.index("-ub") + 1] == "64"
    assert "-n" not in argv


def test_build_argv_passes_no_chat_template_by_default(tmp_path: Path) -> None:
    """Raw FIM requires bypassing the chat template (lab patch to the CLI).

    common_params.enable_chat_template defaults true and the stock diffusion
    example exposes no flag to disable it, so -p would be wrapped in
    <|im_start|>user ... and the FIM structure destroyed.
    """
    argv = _engine(tmp_path).build_argv("p", DllmParams())
    assert "--no-chat-template" in argv


# --- GGML_ASSERT guards (these abort the process, not raise) ---------------


@pytest.mark.parametrize(
    ("params", "needle"),
    [
        (DllmParams(block_length=0), "block_length must be > 0"),
        (DllmParams(max_length=48, block_length=32, steps=64), "divisible by block_length"),
        (DllmParams(max_length=96, block_length=32, steps=16), "num_blocks"),
    ],
)
def test_validate_rejects_combos_that_would_sigabrt(params: DllmParams, needle: str) -> None:
    with pytest.raises(ValueError, match=needle):
        params.validate()


def test_validate_accepts_the_verified_working_combo() -> None:
    DllmParams(max_length=32, block_length=32, steps=64).validate()  # ran on-box


# --- output parsing --------------------------------------------------------


STDERR_SAMPLE = (
    "llama_model_loader: loaded meta data\n"
    "diffusion step: 63/64 [====] 99%\n"
    "total time: 3510.12ms, time per step: 54.84ms, sampling time per step: 0.69ms\n"
    "\n"
    "n % 2 == 0:\n        return True\n"
)


def test_extract_completion_reads_after_the_perf_line() -> None:
    """The CLI prints generation to stderr after its one perf summary line.

    It also strips the prompt itself, so the old find(prompt) search on *stdout*
    never matched and returned the entire log (or "") as if it were code.
    """
    got = _extract_completion(STDERR_SAMPLE, prompt="def is_even(n):\n    if ")
    assert got.startswith("n % 2 == 0:")
    assert "total time" not in got
    assert "diffusion step" not in got


def test_extract_completion_empty_when_no_perf_line() -> None:
    """A failed/blank run must yield "", never the raw log."""
    assert _extract_completion("ggml_cuda_init: found 1 CUDA devices\n", prompt="x") == ""


# --- truncation ------------------------------------------------------------


def test_truncate_fill_trims_the_fixed_span_overrun() -> None:
    """A dLLM fills a fixed-length span, so it over-runs the hole."""
    raw = "a + b\n\ndef subtract(a, b):\n    return a - b\n"
    assert truncate_fill(raw, "\n") == "a + b"


def test_truncate_fill_cuts_where_model_reproduces_suffix() -> None:
    raw = "n % 2 == 0:\n        return True\n    return False\n"
    assert truncate_fill(raw, ":\n        return True\n    return False\n") == "n % 2 == 0"


# --- templates -------------------------------------------------------------


def test_qwen_fim_renders_psm_order() -> None:
    """Sentinels verified present in the Dream-Coder vocab (151659/60/61)."""
    assert QWEN_FIM.render("PRE", "SUF") == "<|fim_prefix|>PRE<|fim_suffix|>SUF<|fim_middle|>"


def test_plain_template_is_prefix_continuation() -> None:
    """The only mode empirically shown to infill correctly on this box."""
    assert PLAIN_TEMPLATE.render("PRE", "SUF") == "PRE"
