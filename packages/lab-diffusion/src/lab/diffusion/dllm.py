"""Thin client for diffusion-LM (dLLM) inference — FIM/infill oriented.

Language diffusion models (LLaDA, Dream, Dream-Coder) denoise a whole block of
``[MASK]`` positions in parallel rather than decoding left-to-right. The dominant
local-fit path on this box is **llama.cpp's ``llama-diffusion-cli``** running a
GGUF-quantised checkpoint (survey note ``language-diffusion`` §4; plan §1.5 +
Phase 7). This module is a *torch-free* adapter over that subprocess, plus a
fallback HTTP adapter shape for when llama-swap can serve a dLLM over an
OpenAI-compatible endpoint.

Design (ADR-073 leaf-package rules): pure stdlib + ``lab.core.settings`` — no
torch, no diffusers, importable in the torch-less gate venv. The heavy lifting is
a subprocess to a native binary; nothing is imported that the gate can't resolve.

Two knobs the survey calls out as the dLLM-specific dials (llama-diffusion-cli
flag in parentheses):

- **steps N** (``--diffusion-steps``) — the quality/speed dial AR models lack.
- **block length** (``--diffusion-block-length``) — LLaDA semi-autoregressive
  block size; 0 = whole-sequence.
- **remasking / decode algorithm** (``--diffusion-algorithm``) — which positions
  get committed each step: low-confidence (LLaDA default), entropy/margin-based,
  random, or origin. See :class:`RemaskAlg`.
- **cfg scale** (``--diffusion-cfg-scale``) and **alg temp**
  (``--diffusion-alg-temp``) — LLaDA classifier-free guidance + Dream algorithm
  temperature.

FIM/infill API:

- :meth:`LlamaDiffusionCli.fill` — fill a masked middle given a prefix + suffix
  (``fill(prefix, suffix, ...)``), the native strength of a bidirectional dLLM.
- :meth:`LlamaDiffusionCli.draft` — plain prompt continuation (``draft(prompt)``).

Every adapter fails **gracefully**: :meth:`available` returns a human-readable
reason string (never raises) when the binary is missing / lacks diffusion support
or the weights are not downloaded, so a sweep driver can mark a cell *skipped*
rather than crash (plan Phase 7 deliverable 3).

Binary path resolution order (settings-driven, ADR-073):
1. explicit ``bin_path=`` argument,
2. ``$LAB_LLAMA_DIFFUSION_CLI_BIN``,
3. ``get_settings().llama_diffusion_cli_bin`` **if the field exists** (a
   recommended lab-core addition — see the module report; read via ``getattr``
   so this file does not require the shared settings edit),
4. the on-box default ``DEFAULT_CLI_BIN``.
"""

from __future__ import annotations

import enum
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol, runtime_checkable

from lab.core.settings import get_settings

# The CUDA llama-diffusion-cli built on-box 2026-07-15 from upstream llama.cpp
# @ 66d65ec29 (b8183) — see ``docs/runbooks`` / the EXP-084 report. The stock
# ``build/bin`` tree is the **Vulkan** build (reports "no devices found" here →
# CPU-only); ``build-cuda/bin`` (llama-swap's) ships only ``llama-server``. This
# tree is built with -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86 and carries a
# baked RPATH, so no LD_LIBRARY_PATH is required (verified via ldd).
DEFAULT_CLI_BIN = Path("/data/apps/_vendor/llama.cpp/build-cuda-diffusion/bin/llama-diffusion-cli")

# VERIFIED 2026-07-15 against the real binary: llama-diffusion-cli does **not**
# print llama.cpp's usual "N tokens per second" / "eval time" perf lines. It
# prints exactly one summary line to **stderr**:
#   "total time: 20325.90ms, time per step: 158.80ms, sampling time per step: 2.15ms"
# and then the generated text. Anchoring on this line is how we split perf from
# generation; the earlier "tokens per second" regexes never matched anything.
_TOTAL_TIME_RE = re.compile(r"total time:\s*([0-9.]+)ms,\s*time per step:\s*([0-9.]+)ms")


class RemaskAlg(enum.IntEnum):
    """Decode / remasking strategy — maps to ``--diffusion-algorithm N``.

    Names + integer codes are taken verbatim from ``llama-diffusion-cli --help``
    on the on-box build (b8183 / 66d65ec29). ``LOW_CONFIDENCE`` is the CLI default
    and LLaDA's published default (keep only high-confidence tokens, remask the
    rest); ``ENTROPY_BASED`` / ``MARGIN_BASED`` are Dream's confidence orderings.
    """

    ORIGIN = 0
    ENTROPY_BASED = 1
    MARGIN_BASED = 2
    RANDOM = 3
    LOW_CONFIDENCE = 4


@dataclass(frozen=True)
class DllmParams:
    """Sampling / denoising knobs for one dLLM generation.

    Defaults mirror the llama-diffusion-cli defaults except ``n_predict`` and
    ``ctx_size`` (unbounded/model defaults are unhelpful for a batched sweep) and
    ``ngl`` (offload everything to GPU — a 7-8B Q4 fits the 12 GB card). The
    step-count / block-length / algorithm triple is the Pareto axis EXP-084
    sweeps.
    """

    steps: int = 128
    block_length: int = 32
    algorithm: RemaskAlg = RemaskAlg.LOW_CONFIDENCE
    alg_temp: float = 0.0
    cfg_scale: float = 0.0
    add_gumbel_noise: bool = False
    #: **Total sequence length** (prompt + generated span) → passed as ``-ub``.
    #: VERIFIED: diffusion-cli.cpp does ``diff_params.max_length = params.n_ubatch``
    #: and masks positions ``[n_input, max_length)``, so the generated span is
    #: ``max_length - n_input``. ``-n``/``n_predict`` is **ignored** by this CLI.
    max_length: int = 128
    #: Retained only for the ollama AR-baseline lane (``num_predict``); the
    #: diffusion CLI ignores ``-n`` entirely — use ``max_length`` instead.
    n_predict: int = 256
    ctx_size: int = 2048
    ngl: int = 999
    temperature: float = 0.0
    seed: int | None = None
    threads: int | None = None
    #: Feed ``-p`` verbatim instead of wrapping it in the model's chat template.
    #: Requires the lab ``--no-chat-template`` patch (see module docstring);
    #: mandatory for raw FIM — the stock CLI always applies the chat template.
    no_chat_template: bool = True

    def with_(self, **kw: object) -> DllmParams:
        """Return a copy with the given fields overridden (sweep ergonomics)."""
        return replace(self, **kw)  # type: ignore[arg-type]

    def validate(self) -> None:
        """Raise ValueError for combos the CLI enforces with ``GGML_ASSERT``.

        These are **hard aborts** (SIGABRT + core dump) in diffusion-cli.cpp, not
        graceful errors, and ``subprocess.run(check=False)`` would otherwise hand
        back a GDB backtrace as if it were generated code. Verified on-box:

        - ``(eps == 0) XOR (block_length == 0)`` — line 627. We never pass eps, so
          ``block_length == 0`` (advertised as "whole-sequence") aborts.
        - ``max_length % block_length == 0`` — line 268.
        - ``steps % (max_length / block_length) == 0`` — line 270, because
          ``steps`` is a *total* split across blocks (``steps_per_block``).
        """
        if self.block_length <= 0:
            raise ValueError(
                "block_length must be > 0: llama-diffusion-cli asserts "
                "(eps == 0) ^ (block_length == 0) and we never pass --diffusion-eps, "
                "so block_length=0 aborts the process (SIGABRT)"
            )
        if self.max_length % self.block_length != 0:
            raise ValueError(
                f"max_length ({self.max_length}) must be divisible by block_length "
                f"({self.block_length}) — GGML_ASSERT in diffusion-cli.cpp:268"
            )
        num_blocks = self.max_length // self.block_length
        if num_blocks > 0 and self.steps % num_blocks != 0:
            raise ValueError(
                f"steps ({self.steps}) must be divisible by num_blocks ({num_blocks} "
                f"= max_length/block_length) — GGML_ASSERT in diffusion-cli.cpp:270"
            )


@dataclass(frozen=True)
class FimTemplate:
    """How a prefix/suffix pair is encoded into a single FIM prompt string.

    dLLMs infill natively, but the CLI takes only a single ``-p`` prompt, so the
    fill-in-the-middle structure is carried by the model's sentinel tokens. Order
    ``"psm"`` = prefix, suffix, middle (Qwen/Dream-Coder convention); ``"spm"`` =
    suffix, prefix, middle. A template with all-empty tokens degrades to a plain
    prefix continuation (for base LMs without FIM training).
    """

    prefix_token: str = ""
    suffix_token: str = ""
    middle_token: str = ""
    order: str = "psm"

    def render(self, prefix: str, suffix: str) -> str:
        pre = f"{self.prefix_token}{prefix}"
        suf = f"{self.suffix_token}{suffix}"
        mid = self.middle_token
        if not (self.prefix_token or self.suffix_token or self.middle_token):
            # No FIM tokens configured → plain continuation of the prefix.
            return prefix
        if self.order == "spm":
            return f"{suf}{pre}{mid}"
        return f"{pre}{suf}{mid}"


#: FIM token sets — **empirically verified 2026-07-15** (they were docs guesses).
#:
#: Dream-Coder-v0-Instruct-7B-Q4 vocab check (gguf-py read of the real GGUF) and
#: a llama-tokenize round-trip confirm the Qwen sentinels *exist and tokenize as
#: single special tokens*: ``<|fim_prefix|>``=151659, ``<|fim_middle|>``=151660,
#: ``<|fim_suffix|>``=151661, and diffusion-cli tokenizes with parse_special=true
#: (``[151659, 750, ..., 151661, 198, 151660]``).
#:
#: **BUT the model does not honour them.** Held-out A/B at temp=0 on this box:
#: a sentinel PSM prompt yields markdown prose ("3. **Modify the Function:**"),
#: while the *same* hole via plain prefix continuation yields the correct fill
#: (``def add(a, b): return `` → `` a +  b``; ``def is_even(n): if `` →
#: `` n % 2 == 0:``). Dream-Coder-v0-**Instruct** inherits these tokens from the
#: Qwen2.5 vocab but is not FIM-sentinel-trained. So the tokens are *correct*
#: and *useless*: they silently degrade output. Prefer :data:`PLAIN_TEMPLATE`
#: for this checkpoint and truncate the over-run (see :func:`truncate_fill`).
QWEN_FIM = FimTemplate("<|fim_prefix|>", "<|fim_suffix|>", "<|fim_middle|>", "psm")
#: Verified present-but-not-honoured on Dream-Coder-v0-Instruct — see QWEN_FIM.
DREAM_FIM = FimTemplate("<|fim_prefix|>", "<|fim_suffix|>", "<|fim_middle|>", "psm")
#: **UNVERIFIABLE / known-wrong.** None of these strings exist in any on-box
#: vocab, and the only LLaDA GGUF here (diffuse-cpp/LLaDA-8B-Instruct-GGUF) has
#: *no embedded tokenizer at all* (``tokenizer.ggml.tokens`` absent) and declares
#: ``general.architecture = "diffuse"``, which upstream llama.cpp cannot load
#: ("unknown model architecture: 'diffuse'"). Do not trust this template until a
#: LLaDA GGUF converted with upstream ``convert_hf_to_gguf.py`` (arch ``llada``)
#: is on box. Kept only as the single point of change.
LLADA_FIM = FimTemplate("<|startofinfill|>", "<|endofprefix|>", "<|infill|>", "psm")
#: Plain prefix continuation — **the only mode empirically shown to infill
#: correctly on this box**. Drops the suffix constraint (the CLI can only mask a
#: trailing span, never a true middle), so pair it with :func:`truncate_fill`.
PLAIN_TEMPLATE = FimTemplate()


@dataclass(frozen=True)
class InfillResult:
    """One dLLM generation outcome (shared shape across adapters)."""

    text: str  # extracted completion (the filled middle for fill(); generation for draft())
    raw_stdout: str  # full CLI/HTTP stdout, for trace/debug
    tokens_out: int
    wall_s: float
    tok_per_s: float
    steps: int
    backend: str  # "llama-diffusion-cli" | "llama-swap-http"
    model: str
    returncode: int = 0


class DllmUnavailable(RuntimeError):
    """Raised by fill()/draft() when the adapter cannot run (skip, don't crash).

    Carries the same human-readable reason :meth:`available` returns, so a driver
    can record it verbatim on a skipped cell.
    """


@runtime_checkable
class SupportsInfill(Protocol):
    """The infill engine contract every lane (dLLM or AR baseline) implements."""

    model_id: str

    def available(self) -> str | None:
        """None if the engine can run; else a human-readable skip reason."""
        ...

    def fill(
        self,
        prefix: str,
        suffix: str,
        *,
        params: DllmParams | None = None,
    ) -> InfillResult: ...

    def draft(self, prompt: str, *, params: DllmParams | None = None) -> InfillResult: ...


def resolve_cli_bin(bin_path: str | Path | None = None) -> Path:
    """Resolve the llama-diffusion-cli path (see module docstring order)."""
    if bin_path is not None:
        return Path(bin_path)
    env = os.environ.get("LAB_LLAMA_DIFFUSION_CLI_BIN")
    if env:
        return Path(env)
    settings_bin = getattr(get_settings(), "llama_diffusion_cli_bin", None)
    if settings_bin:
        return Path(settings_bin)
    return DEFAULT_CLI_BIN


@dataclass
class LlamaDiffusionCli:
    """Subprocess adapter over llama.cpp ``llama-diffusion-cli``.

    ``model_id`` is a friendly label for traces; ``model_path`` is the GGUF on
    disk (None until the weights are downloaded — :meth:`available` reports the
    skip). ``fim_template`` encodes the model's FIM sentinels.
    """

    model_id: str
    model_path: Path | None = None
    bin_path: Path | None = None
    fim_template: FimTemplate = DREAM_FIM
    default_params: DllmParams = field(default_factory=DllmParams)
    ld_library_path: Path | None = None
    timeout_s: float = 600.0
    #: cache for the (bin -> supports diffusion) probe so we run --help once.
    _diffusion_support: bool | None = field(default=None, repr=False, compare=False)

    # -- capability / availability ------------------------------------------

    def resolved_bin(self) -> Path:
        return resolve_cli_bin(self.bin_path)

    def available(self, *, probe_binary: bool = False) -> str | None:
        """Return None if the adapter can run, else a skip reason.

        Pure filesystem checks by default (hermetic — no subprocess). Pass
        ``probe_binary=True`` for a driver preflight that also runs ``--help`` to
        confirm the binary is a *diffusion* build (catches a plain llama.cpp
        build lacking the diffusion CLI feature).
        """
        binp = self.resolved_bin()
        if not binp.exists() or not os.access(binp, os.X_OK):
            return (
                f"binary not downloaded / not executable at {binp} — "
                "llama.cpp diffusion build (llama-diffusion-cli) absent"
            )
        if self.model_path is None:
            return f"weights not downloaded: no GGUF configured for dLLM '{self.model_id}'"
        if not self.model_path.exists():
            return f"weights not downloaded: {self.model_path} (dLLM '{self.model_id}')"
        if probe_binary and not self.supports_diffusion():
            return (
                f"binary lacks diffusion support: {binp} has no --diffusion-steps flag "
                "(non-diffusion llama.cpp build)"
            )
        return None

    def supports_diffusion(self) -> bool:
        """Run ``<bin> --help`` once and check for the ``--diffusion-steps`` flag."""
        if self._diffusion_support is not None:
            return self._diffusion_support
        binp = self.resolved_bin()
        if not binp.exists():
            self._diffusion_support = False
            return False
        try:
            proc = subprocess.run(  # trusted on-box binary, fixed argv
                [str(binp), "--help"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=30.0,
                env=self._child_env(),
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            self._diffusion_support = False
            return False
        out = proc.stdout + proc.stderr
        self._diffusion_support = "--diffusion-steps" in out
        return self._diffusion_support

    # -- generation ---------------------------------------------------------

    def fill(
        self,
        prefix: str,
        suffix: str,
        *,
        params: DllmParams | None = None,
    ) -> InfillResult:
        """Fill a masked middle between ``prefix`` and ``suffix`` (native FIM)."""
        prompt = self.fim_template.render(prefix, suffix)
        return self._generate(prompt, params or self.default_params)

    def draft(self, prompt: str, *, params: DllmParams | None = None) -> InfillResult:
        """Plain prompt continuation (no FIM structure)."""
        return self._generate(prompt, params or self.default_params)

    def build_argv(self, prompt: str, params: DllmParams) -> list[str]:
        """Construct the llama-diffusion-cli argv (pure — unit-testable)."""
        assert self.model_path is not None  # available() guards this at call sites
        params.validate()
        binp = self.resolved_bin()
        argv: list[str] = [
            str(binp),
            "-m",
            str(self.model_path),
            "-p",
            prompt,
            # -ub IS the generation-length dial: diffusion-cli sets
            # max_length = n_ubatch and masks [n_input, max_length). Passing -n
            # here would be a no-op (verified by reading diffusion-cli.cpp:642).
            "-ub",
            str(params.max_length),
            "-c",
            str(params.ctx_size),
            "-ngl",
            str(params.ngl),
            "--diffusion-steps",
            str(params.steps),
            "--diffusion-block-length",
            str(params.block_length),
            "--diffusion-algorithm",
            str(int(params.algorithm)),
            "--diffusion-alg-temp",
            _fmt_float(params.alg_temp),
            "--diffusion-cfg-scale",
            _fmt_float(params.cfg_scale),
            "--temp",
            _fmt_float(params.temperature),
        ]
        if params.add_gumbel_noise:
            argv += ["--diffusion-add-gumbel-noise", "1"]
        if params.no_chat_template:
            argv += ["--no-chat-template"]
        if params.seed is not None:
            argv += ["--seed", str(params.seed)]
        if params.threads is not None:
            argv += ["-t", str(params.threads)]
        return argv

    def _generate(self, prompt: str, params: DllmParams) -> InfillResult:
        reason = self.available()
        if reason is not None:
            raise DllmUnavailable(reason)
        argv = self.build_argv(prompt, params)
        t0 = time.monotonic()
        try:
            proc = subprocess.run(  # trusted on-box binary, argv from build_argv
                argv,
                capture_output=True,
                text=True,
                # A dLLM commits tokens in parallel, so a mid-denoise span can end
                # on a partial multi-byte character; strict UTF-8 decoding then
                # raises UnicodeDecodeError and kills the cell. Observed on-box
                # with max_length=128 (byte 0x8c). Never fail a run over bytes.
                errors="replace",
                timeout=self.timeout_s,
                env=self._child_env(),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise DllmUnavailable(
                f"llama-diffusion-cli timed out after {self.timeout_s:.0f}s for '{self.model_id}'"
            ) from exc
        except OSError as exc:
            raise DllmUnavailable(f"llama-diffusion-cli exec failed: {exc}") from exc
        wall_s = time.monotonic() - t0
        # VERIFIED: the CLI writes *everything* (load logs, the step progress bar,
        # the perf summary AND the generated text) to stderr via LOG_INF; stdout
        # stays empty on a successful run. Parsing stdout — as this adapter did
        # before it was ever executed — yields "" for every cell.
        if proc.returncode != 0:
            # A GGML_ASSERT violation aborts with SIGABRT (-6) and dumps a GDB
            # backtrace to stdout; check=False would otherwise let that backtrace
            # flow onward as if it were model output.
            tail = "\n".join((proc.stderr or "").strip().splitlines()[-3:])
            raise DllmUnavailable(
                f"llama-diffusion-cli failed (rc={proc.returncode}) for "
                f"'{self.model_id}': {tail[:400]}"
            )
        completion = _extract_completion(proc.stderr, prompt)
        toks_out, tok_s = _parse_perf(proc.stderr, completion, wall_s)
        return InfillResult(
            text=completion,
            raw_stdout=proc.stderr,  # stderr is the real output stream here
            tokens_out=toks_out,
            wall_s=wall_s,
            tok_per_s=tok_s,
            steps=params.steps,
            backend="llama-diffusion-cli",
            model=self.model_id,
            returncode=proc.returncode,
        )

    def _child_env(self) -> dict[str, str]:
        env = dict(os.environ)
        ld = self.ld_library_path or self.resolved_bin().parent
        existing = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{ld}:{existing}" if existing else str(ld)
        return env


@dataclass
class LlamaSwapHttp:
    """Fallback HTTP adapter shape — for when llama-swap serves a dLLM.

    llama-swap fronts model servers on an OpenAI-compatible surface; if/when a
    diffusion server exposes ``/v1/completions`` behind it, this adapter drives
    it with the standard params. Note the box gotcha: **litellm/llama-swap
    proxy aliases carry a ``-local`` suffix** (see CLAUDE.md), so the served name
    is ``f"{model_id}-local"`` unless ``served_model`` overrides it. Stdlib-only
    (urllib) — no httpx dependency in the gate venv.
    """

    model_id: str
    base_url: str | None = None  # defaults to settings.llama_swap_url
    served_model: str | None = None  # defaults to f"{model_id}-local"
    fim_template: FimTemplate = QWEN_FIM
    default_params: DllmParams = field(default_factory=DllmParams)
    timeout_s: float = 600.0

    def _url(self) -> str:
        base = self.base_url or get_settings().llama_swap_url
        return base.rstrip("/") + "/v1/completions"

    def _model_name(self) -> str:
        return self.served_model or f"{self.model_id}-local"

    def available(self) -> str | None:
        # We cannot cheaply prove the alias is registered without a call; the
        # honest degraded default is to declare the shape not-yet-wired so a
        # driver skips it rather than hanging on a missing route. Flip to None
        # (or implement a /v1/models probe) once a dLLM is actually served.
        return (
            "llama-swap dLLM serving not wired — llama-diffusion-cli is a batch "
            "binary, not a server; use LlamaDiffusionCli (see Phase-7 report)"
        )

    def fill(self, prefix: str, suffix: str, *, params: DllmParams | None = None) -> InfillResult:
        return self.draft(self.fim_template.render(prefix, suffix), params=params)

    def draft(self, prompt: str, *, params: DllmParams | None = None) -> InfillResult:
        p = params or self.default_params
        body = json.dumps(
            {
                "model": self._model_name(),
                "prompt": prompt,
                "max_tokens": p.n_predict,
                "temperature": p.temperature,
                # dLLM-specific knobs passed through as extra fields; a
                # diffusion-aware server reads them, a plain one ignores them.
                "diffusion_steps": p.steps,
                "diffusion_block_length": p.block_length,
                "diffusion_algorithm": int(p.algorithm),
                **({"seed": p.seed} if p.seed is not None else {}),
            }
        ).encode("utf-8")
        req = urllib.request.Request(  # noqa: S310  # fixed http(s) lab endpoint
            self._url(), data=body, headers={"Content-Type": "application/json"}
        )
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:  # noqa: S310
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            raise DllmUnavailable(
                f"llama-swap request failed for '{self.model_id}': {exc}"
            ) from exc
        wall_s = time.monotonic() - t0
        choices = payload.get("choices") or [{}]
        text = str(choices[0].get("text", ""))
        usage = payload.get("usage") or {}
        toks = int(usage.get("completion_tokens", len(text.split())))
        tok_s = toks / wall_s if wall_s > 0 else 0.0
        return InfillResult(
            text=text,
            raw_stdout=json.dumps(payload),
            tokens_out=toks,
            wall_s=wall_s,
            tok_per_s=tok_s,
            steps=p.steps,
            backend="llama-swap-http",
            model=self._model_name(),
        )


# --- parsing helpers -------------------------------------------------------


def _fmt_float(v: float) -> str:
    """Compact float rendering for CLI args (avoids 1e-06 style)."""
    return f"{v:.6f}".rstrip("0").rstrip(".") or "0"


def _extract_completion(stderr: str, prompt: str) -> str:
    """Isolate the generated span from the CLI's stderr stream.

    VERIFIED against the real binary rather than assumed: diffusion-cli already
    strips the prompt itself (``output_tokens.erase(begin, begin + n_input)``)
    and then prints *only* the generated span, immediately after its one-line
    perf summary. So the reliable split is the ``total time: ...`` anchor, not a
    prompt-prefix search (the prompt never appears in the output at all, which
    made the old ``find(prompt)`` fall through to returning the whole log).
    """
    del prompt  # the CLI never echoes it; kept for signature stability
    m = _TOTAL_TIME_RE.search(stderr)
    if m:
        # The summary line continues past the regex match (", sampling time per
        # step: ...ms"), so skip to the end of that whole line before slicing.
        nl = stderr.find("\n", m.end())
        if nl != -1:
            return stderr[nl + 1 :].lstrip("\n").strip()
    # No perf line → generation failed or the binary changed; don't hand back the
    # whole log as if it were code.
    return ""


def truncate_fill(text: str, suffix: str = "", *, single_line: bool = True) -> str:
    """Trim a dLLM span-fill down to the intended hole.

    The CLI masks a *fixed-length* trailing span, so the model keeps generating
    past the hole to fill its budget (verified: ``def is_even(n): if `` →
    `` n % 2 == 0:\\n        return True\\n    else: ...``). For grading we need
    just the hole, so cut at the first line boundary and/or where the model has
    started reproducing the suffix.
    """
    out = text
    head = suffix.lstrip("\n").splitlines()[0].strip() if suffix.strip() else ""
    if head:
        idx = out.find(head)
        if idx != -1:
            out = out[:idx]
    if single_line:
        out = out.splitlines()[0] if out.splitlines() else ""
    return out.rstrip()


def _parse_perf(stderr: str, completion: str, wall_s: float) -> tuple[int, float]:
    """Recover (tokens_out, tok/s) from the diffusion CLI's summary line.

    NOTE (honesty): llama-diffusion-cli reports *no* token counts — only
    ``total time`` / ``time per step``. A dLLM denoises a whole span in parallel,
    so "tokens per second" is not a native quantity the way it is for an AR
    decoder. ``tokens_out`` is therefore a **whitespace-word approximation** of
    the returned span and ``tok_per_s`` is derived from it; treat both as
    indicative. The step-rate (``time per step``) is the exact, model-reported
    number and is the metric worth comparing across configs.
    """
    toks = max(1, len(completion.split()))
    m = _TOTAL_TIME_RE.search(stderr)
    if m:
        total_ms = float(m.group(1))
        if total_ms > 0:
            return toks, toks / (total_ms / 1000.0)
    return toks, (toks / wall_s if wall_s > 0 else 0.0)


def find_gguf(model_dir: Path | None, *patterns: str) -> Path | None:
    """First GGUF under ``model_dir`` matching any glob (weights discovery).

    Searches **recursively**: the weights land in a HuggingFace cache, where a
    GGUF lives at ``<cache>/models--<org>--<repo>/snapshots/<rev>/x.gguf``, never
    at the top level. A non-recursive glob silently finds nothing and every dLLM
    cell reports "weights not downloaded" despite the GGUF being on disk.
    """
    if model_dir is None or not model_dir.exists():
        return None
    for pat in patterns:
        hits = sorted(model_dir.glob(pat)) or sorted(model_dir.glob(f"**/{pat}"))
        if hits:
            return hits[0]
    # Fall back to any *.gguf so a differently-named quant is still found.
    any_gguf = sorted(model_dir.glob("*.gguf")) or sorted(model_dir.glob("**/*.gguf"))
    return any_gguf[0] if any_gguf else None


def cli_on_path() -> Path | None:
    """llama-diffusion-cli on $PATH, if any (diagnostic convenience)."""
    found = shutil.which("llama-diffusion-cli")
    return Path(found) if found else None


__all__ = [
    "DEFAULT_CLI_BIN",
    "DREAM_FIM",
    "LLADA_FIM",
    "PLAIN_TEMPLATE",
    "QWEN_FIM",
    "DllmParams",
    "DllmUnavailable",
    "FimTemplate",
    "InfillResult",
    "LlamaDiffusionCli",
    "LlamaSwapHttp",
    "RemaskAlg",
    "SupportsInfill",
    "cli_on_path",
    "find_gguf",
    "resolve_cli_bin",
    "truncate_fill",
]
