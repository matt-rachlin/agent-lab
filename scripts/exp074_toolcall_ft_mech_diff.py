"""EXP-074 — mechanistic diff of the tool-calling SFT (qwen3-4b base vs FT).

Pre-reg: ``docs/exp/EXP-074-toolcall-ft-mech-diff.md``.

Cross-model activation patching of base qwen3-4b vs the tool-call fine-tune
(merged fp16). Question: is the FT behavioral change *localized* to a compact
band of layers/components, or *diffuse* across depth? Headline metric is the
**tool-call logit difference** at the first assistant-generation position,
``logit_diff = logit[t_tc] - logit[t_nl]`` (both build-time constants resolved
against the Qwen3 tokenizer, below). The gap ``logit_diff_FT - logit_diff_base``
on a tool-requiring prompt is the total behavioral shift the FT installed; the
per-layer/component cross-model patch curve localizes it.

Structure (what is real-CPU vs GPU-guarded):
  * REAL on CPU (unit-tested in ``tests/unit/test_exp074_metrics.py``):
      - the target-token constants (resolved once, recorded here),
      - the pure-numeric localization statistics H1 ``loc_frac`` /
        ``band_width_80``, H2 ``mlp_share``, H3 Spearman consistency,
        H4 specificity — the raw-logit ``gap_nontool`` TOST (reported) AND the
        amended behavioral ``Δp`` gate (``softmax_prob``; §Amendment 2026-07-14),
        and the two-level (seed + within-seed) bootstrap.
  * GPU-guarded (only executes when a model is actually loaded — the grid run
    on the 3080 Ti; NOT run at author time):
      - :func:`load_base_handle` / :func:`load_ft_handle` (TransformerLens),
      - :func:`logit_diff` / :func:`cache_activations` / :func:`patched_logit_diff`,
      - :func:`run_grid` (the staged single-model-resident patch orchestration).

Invariants (pre-reg §Invariants): ExpRun (incremental trace + checkpoint +
MLflow) wraps the cell loop; labjobs ``Job`` + ``bar.update`` for visibility.
NO ``# CONTAINER_SPEC`` — this is a mechanistic interp probe with no agent tools
(ADR-039 N/A; ADR-053 §3 / ADR-054 §5). Run via ``.venv-interp/bin/python``
(TransformerLens), NOT lab-dispatch (which hardcodes ``.venv``). GPU coordination
via ``lab.platform.gpu_coordination`` (probe + ``lab.core.gpu_lease``); one 4B model resident at a time (12 GB budget).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import shutil
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "analysis" / "EXP-074"
PRE_REG = "docs/exp/EXP-074-toolcall-ft-mech-diff.md"
BANK_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "exp074-toolcall-pairs-v0.1.yaml"

# --- Subject models (pre-reg §Setup) ---------------------------------------
BASE_TL_NAME = "Qwen/Qwen3-4B"  # in .venv-interp's OFFICIAL_MODEL_NAMES
BASE_HF_PATH = Path("/data/lab/models/hf/qwen3-4b")
FT_MERGED_PATH = Path("/data/lab/ft/out/merged_fp16")
TRAIN_MIX_PATH = Path("/data/lab/ft/data/train_mix.jsonl")

N_LAYERS = 36  # qwen3-4b
D_MODEL = 2560

# --- RESIDUAL-STREAM BASIS DEVIATION (2026-07-12 memory-safety fix) ---------
# Both models are now loaded via ``from_pretrained_no_processing`` at fp16
# (see load_base_handle / load_ft_handle) to keep a single 4B fp32 load from
# OOM-killing the box. Consequence for the pre-reg: ``no_processing`` SKIPS
# LayerNorm folding + weight centering, so the residual stream is in the
# model's UNFOLDED basis, not the processed/folded basis the pre-reg's §Setup
# assumed. This does NOT invalidate the localization result:
#   * The headline metric is a WITHIN-BASIS logit difference
#     (logit[t_tc] - logit[t_nl]) read at the unembedding — folding is an exact
#     reparameterisation of the forward pass, so these logits (and therefore
#     every gap / recovery-curve value) are numerically the same up to fp16
#     round-off.
#   * The cross-model patch is CONSISTENT because BOTH base and FT use the
#     IDENTICAL unfolded fp16 basis, so a cached resid/attn_out/mlp_out tensor
#     from one model drops into the other at the same hook point with matching
#     coordinates. What layers carry the FT effect (H1 loc_frac, H2 mlp_share,
#     H3 rho, H4 specificity) is preserved.
#   * ONLY the absolute residual REPRESENTATION differs (unfolded vs folded);
#     no statistic here reads the raw residual in an absolute, cross-basis way.
# ACTION FOR THE HUMAN: reconcile pre-reg §Setup — record that the load is
# fp16 + no_processing (unfolded basis) and that H1-H4 remain valid as a
# within-basis logit-difference localization. See the verbatim note in the
# fix's ship summary.

# --- Metric target tokens (pre-reg Dispatch dep 4 — BUILD-TIME CONSTANTS) ---
# Resolved once against the Qwen3-4B tokenizer at /data/lab/models/hf/qwen3-4b
# on 2026-07-11 (CPU, tokenizer only) and recorded here so the metric does not
# drift per prompt:
#
#   t_tc  = <tool_call>  -> single special token id 151657
#           (`tok.convert_tokens_to_ids("<tool_call>") == 151657`; it is the
#            token the Qwen3 chat template uses to OPEN a tool call, emitted as
#            the assistant's first content token on a tool-requiring prompt.)
#   t_nl  = "The"        -> token id 785
#           (the canonical natural-language-answer opener: with enable_thinking
#            =False the generation prompt ends `...</think>\n\n`, so the first
#            generated content token starts fresh (no leading space) and a NL
#            answer to these factual questions overwhelmingly opens with "The").
#
# The metric is measured with enable_thinking=False so the first-generation
# position is the real answer opener (<tool_call> vs NL word), NOT the shared
# `<think>` token both models would emit first under thinking mode. The pilot
# sanity floor (pre-reg Kill criteria) validates these ids: if FT *generates* a
# tool call but logit_diff is flat, the token resolution is off.
TOOL_CALL_TOKEN_ID = 151657  # t_tc — "<tool_call>"
NL_OPENER_TOKEN_ID = 785  # t_nl — "The"

# --- Matrix (pre-reg §Matrix) ----------------------------------------------
# Component hook points patched per layer L: "blocks.{L}.hook_{COMPONENT}".
COMPONENTS = ("resid_post", "attn_out", "mlp_out")  # resid_post is primary
PRIMARY_COMPONENT = "resid_post"
DEFAULT_N_PAIRS = 96
DEFAULT_SEEDS = (1, 2, 3, 4, 5, 6, 7, 8)
SEED_BASE = 20260711  # random.Random(SEED_BASE + s) per pre-reg §Seeds
DEFAULT_BOOTSTRAP_B = 5000
TOP_K_LAYERS = math.ceil(N_LAYERS / 4)  # 9 — pre-reg H1 top-25%-of-layers
H4_EQUIV_MARGIN = 0.10  # logits — pre-reg H4 TOST margin (LN-floor convention)

# --- Amended behavioral H4 gate (EXP doc §Amendment 2026-07-14 §2) ----------
# The pre-reg raw-logit ``gap_nontool`` TOST (margin above) reads a per-model
# logit-SCALE artifact, not behavior (diagnosis:
# ``analysis/EXP-074/h4-diagnosis-2026-07-14/verdict.md`` — base runs a ~1.4x
# hotter logit distribution than FT, so differencing raw cross-model logits on
# ``t_nl`` surfaces a spurious gap that a tool-irrelevant placebo pair
# reproduces exactly). The amendment replaces the GATED H4 statistic with the
# tool-call PROBABILITY delta on the control (matched_non_tool) prompts, read at
# the first-generation position:
#
#     Δp = p_FT(<tool_call>) - p_base(<tool_call>)     H4 PASSES iff |Δp| ≤ 1e-6
#
# ``p(<tool_call>)`` is a FULL-vocab softmax probability (see :func:`softmax_prob`
# / :func:`tool_call_prob`). It must NOT be a two-token restricted softmax nor a
# log-prob difference: both reduce to ``logit[t_tc] - logit[t_nl]`` (the logsumexp
# cancels), reintroducing the confound; only the full-vocab normaliser removes
# the per-model temperature difference. The raw ``gap_nontool`` is retained as a
# REPORTED (non-gated) continuity statistic so the finding can compare the two.
DP_EQUIV_MARGIN = 1e-6  # probability — amended H4 behavioral gate margin

# A minimal tool declaration used to render tool-requiring prompts through the
# Qwen3 chat template. The specific schema is not load-bearing (the metric is a
# single-position logit read); a generic tool is declared so the template emits
# the tool-calling system preamble.
DEFAULT_TOOL = {
    "type": "function",
    "function": {
        "name": "invoke_tool",
        "description": "Call an external tool/service to fulfil the user request.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "the request"}},
            "required": ["query"],
        },
    },
}


# ===========================================================================
# Prompt bank
# ===========================================================================
def load_bank(path: Path = BANK_PATH) -> list[dict[str, str]]:
    """Load the paired template bank (docs/exp/_data/exp074-toolcall-pairs)."""
    import yaml  # local import: keeps import-time deps minimal

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    pairs = [
        {
            "id": str(p["id"]),
            "category": str(p["category"]),
            "tool_prompt": str(p["tool_prompt"]),
            "nontool_prompt": str(p["nontool_prompt"]),
        }
        for p in data["pairs"]
    ]
    return pairs


def stratified_draw(bank: list[dict[str, str]], n_pairs: int, seed: int) -> list[dict[str, str]]:
    """Independent stratified ``n_pairs``-subsample for one seed.

    Draws ``n_pairs / n_categories`` pairs from each category with
    ``random.Random(SEED_BASE + seed)`` — the seed axis of variance the
    localization claim must generalize over (pre-reg §Seeds). ``n_pairs`` must
    divide evenly into the number of categories (96 / 8 = 12).
    """
    by_cat: dict[str, list[dict[str, str]]] = {}
    for p in bank:
        by_cat.setdefault(p["category"], []).append(p)
    cats = sorted(by_cat)
    if n_pairs % len(cats) != 0:
        raise ValueError(f"n_pairs={n_pairs} not divisible by n_categories={len(cats)}")
    per_cat = n_pairs // len(cats)
    rng = random.Random(SEED_BASE + seed)
    drawn: list[dict[str, str]] = []
    for cat in cats:
        pool = list(by_cat[cat])
        if len(pool) < per_cat:
            raise ValueError(f"category {cat} has {len(pool)} pairs < {per_cat} needed")
        drawn.extend(rng.sample(pool, per_cat))
    rng.shuffle(drawn)
    return drawn


def build_prompt(tokenizer: Any, user_content: str, *, with_tool: bool) -> str:
    """Render one prompt through the Qwen3 chat template (string form).

    ``with_tool=True`` declares :data:`DEFAULT_TOOL` in the system preamble (a
    tool-requiring prompt); ``with_tool=False`` declares no tool (the matched
    non-tool member). ``enable_thinking=False`` so the first generation position
    is the real answer opener — see the metric-token note above.
    """
    tools = [DEFAULT_TOOL] if with_tool else None
    return str(
        tokenizer.apply_chat_template(
            [{"role": "user", "content": user_content}],
            tools=tools,
            add_generation_prompt=True,
            tokenize=False,
            enable_thinking=False,
        )
    )


# ===========================================================================
# GPU-GUARDED model loading + metric (executes only when a model is loaded)
# ===========================================================================
def _require_cuda(allow_cpu: bool) -> str:
    """Return the device for the grid; refuse silent CPU fallback at 4B.

    Pre-reg Kill criteria: "never let the grid run degrade to CPU-fallback
    silently at 4B (it will not finish)". CPU is allowed only with an explicit
    ``--allow-cpu`` (e.g. a tiny ``--limit`` smoke), never by default.
    """
    import torch  # pyright: ignore[reportMissingImports]

    if torch.cuda.is_available():
        return "cuda"
    if allow_cpu:
        return "cpu"
    raise RuntimeError(
        "CUDA not available and --allow-cpu not set. The EXP-074 grid must not "
        "silently degrade to CPU at 4B (pre-reg Kill criteria). Free the GPU "
        "(gpu_lease) or pass --allow-cpu for a tiny smoke only."
    )


def _folded_ram_preflight() -> None:
    """Refuse the folded-LN re-fold when RAM is too tight to survive it.

    TransformerLens' ``from_pretrained`` folding pass upcasts the 4B state dict
    to fp32 for the LN-fold + weight-centering math REGARDLESS of the target
    dtype (bf16/fp16 only set the *output* param dtype), so the CPU transient
    peaks **>48 GB** for this model. On 2026-07-23 that OOM-crashed this 62 GB
    box (session logout) even under a 48 GB cgroup cap — the cap killed the unit
    but system-wide pressure still took the login session. This guard makes the
    folded path self-protecting: it raises BEFORE any load when the box cannot
    absorb the transient, so ``EXP074_FOLDED_LN=1`` can never re-trigger the
    crash here. Use a >=~80 GB-RAM host for the registered folded path, or the
    analytical per-layer LN-scale normalization (no re-fold) for the
    amendment-item-1 scale match.
    """
    need_gb = 60.0
    try:
        with open("/proc/meminfo") as fh:
            avail_kb = next(int(ln.split()[1]) for ln in fh if ln.startswith("MemAvailable:"))
    except (OSError, StopIteration):
        return  # cannot introspect (non-Linux / unusual env) — do not block
    avail_gb = avail_kb / 1024 / 1024
    if avail_gb < need_gb:
        raise MemoryError(
            f"EXP074_FOLDED_LN=1 refused: the folded-LN re-fold of the 4B peaks "
            f">48 GB CPU RAM (TL upcasts to fp32 for folding) and OOM-crashed "
            f"this box on 2026-07-23; needs ~{need_gb:.0f} GB free but only "
            f"{avail_gb:.1f} GB is available. Run on a larger-RAM host, or use "
            f"the analytical per-layer LN-scale normalization instead of a "
            f"re-fold for the F-066 amendment-item-1 scale match."
        )


def load_base_handle(device: str) -> Any:
    """Load base qwen3-4b into a HookedTransformer cache handle (GPU).

    ``Qwen/Qwen3-4B`` is in this ``.venv-interp``'s ``OFFICIAL_MODEL_NAMES``, so
    TransformerLens loads it directly (weights present locally). GPU-guarded:
    only called inside :func:`run_grid`.

    MEMORY-SAFE LOAD (2026-07-12): fp16 + ``from_pretrained_no_processing``.
    A default ``from_pretrained`` loads the 4B at fp32 (~16 GB of weights) and
    runs fp32 LayerNorm-folding with large CPU-side intermediates — that spiked
    system RAM and OOM-killed Postgres on this 12 GB / 62 GB box. ``dtype=
    "float16"`` halves the weight memory and the processing intermediates;
    ``no_processing=True`` skips the LN-folding pass entirely. See the
    residual-stream-basis note in the module + pre-reg (both models use the
    identical unfolded fp16 basis, so the within-basis cross-model logit diff
    is unaffected).
    """
    from lab.interp.hooks import install_activation_cache

    # Amendment item 1 (F-066 §Caveats, gate to validity_passed): the registered
    # bf16/folded-LayerNorm path. Folding absorbs each block's LN gain into the
    # following matrices, so per-layer recovery mass is NOT confounded by
    # depth-dependent LN-scale drift — the residual scale caveat on H1/H2. The GPU
    # side fits (8 GB bf16 weights, one model resident via SpilledPairCache), but
    # the *CPU-side folding transient* peaks >48 GB (TL upcasts to fp32 for the
    # fold), which OOM-crashed this 62 GB box on 2026-07-23 — so this path is
    # gated behind a RAM preflight and is INFEASIBLE on this host. It stays here,
    # flag-gated OFF, for a larger-RAM box; the default below is the validated,
    # box-safe unfolded-fp16 load. See :func:`_folded_ram_preflight`.
    if os.environ.get("EXP074_FOLDED_LN") == "1":
        _folded_ram_preflight()  # raises on this box before any load — never OOMs
        dt = "float32" if device == "cpu" else "bfloat16"
        return install_activation_cache(BASE_TL_NAME, device=device, dtype=dt, no_processing=False)
    # GPU: fp16 (box-safety fix, unchanged). CPU: fp32 — half-precision matmul/
    # LayerNorm kernels are largely "not implemented for Half" on CPU, so the
    # fp16 path errors there; fp32 fits the 4B in the 64 GB box RAM (run capped).
    dtype = "float32" if device == "cpu" else "float16"
    return install_activation_cache(BASE_TL_NAME, device=device, dtype=dtype, no_processing=True)


def load_ft_handle(device: str) -> Any:
    """Load the merged-fp16 FT into a HookedTransformer cache handle (GPU).

    Per pre-reg §Setup + Dispatch dep 3: build an ``AutoModelForCausalLM`` from
    ``/data/lab/ft/out/merged_fp16`` (same qwen3 arch as base) and inject it into
    TransformerLens via ``from_pretrained_no_processing("Qwen/Qwen3-4B",
    hf_model=...)`` so the FT weights are wrapped in the SAME unfolded fp16 basis
    as :func:`load_base_handle`.

    MEMORY-SAFE LOAD (2026-07-12): mirrors :func:`load_base_handle`.
      * The HF model is loaded fp16 with ``low_cpu_mem_usage=True`` so the
        checkpoint streams into place instead of materialising a second fp32
        copy of the weights in CPU RAM.
      * ``from_pretrained_no_processing`` (NOT ``from_pretrained``) — skips the
        fp32-heavy LN-folding pass TransformerLens itself warns against at
        reduced precision, and keeps the residual basis identical to base.
      * After TL has absorbed the weights, the standalone HF copy is dropped
        (``del hf_model`` + ``gc.collect`` + ``empty_cache``) so only ONE 4B
        weight set stays resident.

    BLOCKS (pre-reg Dispatch dep 3): the FT-into-TL load smoke — confirm this
    loads AND reproduces the FT's tool-calling generation on a ~8-prompt pilot —
    is a SEPARATE GPU-window gate, not run at author time. This function is only
    invoked inside :func:`run_grid`.
    """
    import gc

    import torch  # pyright: ignore[reportMissingImports]
    from lab.interp.hooks import ActivationCacheHandle
    from transformers import (  # pyright: ignore[reportMissingImports]
        AutoModelForCausalLM,
    )

    folded = os.environ.get("EXP074_FOLDED_LN") == "1"
    tl = __import__("transformer_lens")
    if folded:
        _folded_ram_preflight()  # raises on this box before any load — never OOMs
        # Amendment item 1 mirror of load_base_handle: fold the FT into the SAME
        # registered folded-LN basis so the cross-model logit diff and per-layer
        # recovery are compared in matched, LN-scale-free coordinates. HF weights
        # loaded bf16; TL's from_pretrained (NOT _no_processing) runs the LN-fold +
        # centering — but the fold upcasts to fp32 (>48 GB CPU peak), gated above.
        hf_model = AutoModelForCausalLM.from_pretrained(
            str(FT_MERGED_PATH),
            torch_dtype=(torch.float32 if device == "cpu" else torch.bfloat16),
            low_cpu_mem_usage=True,
        )
        model = tl.HookedTransformer.from_pretrained(
            BASE_TL_NAME,
            hf_model=hf_model,
            device=device,
            dtype=("float32" if device == "cpu" else "bfloat16"),
        )
        del hf_model
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        return ActivationCacheHandle(model)

    # TL params: fp16 on GPU (box-safety fix, unchanged); fp32 on CPU because
    # fp16 CPU kernels are largely unimplemented ("not implemented for Half").
    # The HF checkpoint is stored fp16 on disk, so it is ALWAYS loaded fp16
    # (no precision to gain from an fp32 load — TL upcasts to fp32 params on CPU
    # from the same fp16 values); this also halves the CPU load transient
    # (~24 GB peak instead of two co-resident fp32 copies at ~42 GB).
    tl_dtype = "float32" if device == "cpu" else "float16"
    hf_model = AutoModelForCausalLM.from_pretrained(
        str(FT_MERGED_PATH),
        torch_dtype=torch.float16,
        low_cpu_mem_usage=True,
    )
    model = tl.HookedTransformer.from_pretrained_no_processing(
        BASE_TL_NAME,
        hf_model=hf_model,
        device=device,
        dtype=tl_dtype,
    )
    # Free the standalone HF weight copy now that TL owns its own parameters;
    # otherwise two 4B fp16 weight sets sit in CPU RAM simultaneously.
    del hf_model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return ActivationCacheHandle(model)


def logit_diff(handle: Any, prompt: str) -> float:
    """Tool-call logit difference at the first assistant-generation position.

    ``logit[t_tc] - logit[t_nl]`` read from the logits at the final input
    position (which predict the first generated token). GPU-guarded (needs a
    loaded model); the numeric localization statistics below never call this.
    """
    logits = handle.logits(prompt)  # [batch, seq, vocab]
    row = logits[0, -1, :]
    return float(row[TOOL_CALL_TOKEN_ID].item() - row[NL_OPENER_TOKEN_ID].item())


def tool_call_prob(handle: Any, prompt: str) -> float:
    """Full-vocab softmax probability of ``<tool_call>`` at the first-gen position.

    The amended (2026-07-14) behavioral H4 statistic (§Amendment 2026-07-14 §2):
    ``p(<tool_call>) = softmax(logits[0, -1, :])[t_tc]``. This is the GPU twin of
    the pure-numeric :func:`softmax_prob` — read at the same position as
    :func:`logit_diff`, but as a proper full-vocab probability so the base/FT
    logit-scale confound is normalised away (a raw-logit or restricted-softmax
    contrast would not). Softmax is taken in fp32 to avoid fp16 under/overflow on
    the ~151k-vocab row. GPU-guarded (needs a loaded model).
    """
    import torch  # pyright: ignore[reportMissingImports]

    logits = handle.logits(prompt)  # [batch, seq, vocab]
    row = logits[0, -1, :].float()
    return float(torch.softmax(row, dim=-1)[TOOL_CALL_TOKEN_ID].item())


def hook_point(layer: int, component: str) -> str:
    """TransformerLens hook point for ``component`` at ``layer``."""
    return f"blocks.{layer}.hook_{component}"


def cache_activations(
    handle: Any, prompt: str, layers: list[int], components: tuple[str, ...]
) -> dict[str, Any]:
    """Cache per-(layer, component) activations for one prompt, on CPU.

    A per-layer residual is ``[seq, 2560]`` — cheap to hold on CPU across the
    single-model-resident stages. Returns ``{hook_point: cpu_tensor}``. GPU-
    guarded (the forward needs a loaded model).

    MEMORY: the ``names_filter`` is passed straight into ``run_with_cache`` so
    the GPU-side cache holds ONLY these (layer, component) tensors — never the
    full default cache (attention scores/patterns, q/k/v/z, mlp pre/post over
    all 36 layers), which co-resident with the 8 GB fp16 weights OOMs the
    12 GB card. The three patched components are all the grid ever reads.
    """
    points = [hook_point(layer, c) for layer in layers for c in components]
    cache = handle.forward(prompt, names_filter=points)
    return {hp: cache[hp].detach().to("cpu") for hp in points if hp in cache}


class SpilledPairCache:
    """Per-pair activation cache backed by DISK instead of RAM.

    Holding all 96 pairs x 108 hooks resident is 8.6 GiB per cache (prompts measured at
    173 chat-templated tokens x 2560 x fp16 = 0.84 MB per tensor), and stages 2-3 keep
    TWO alive — 17.1 GiB. Worse, that is ~10,000 small allocations, which fragments the
    heap so thoroughly that freed model memory cannot be returned to the OS
    (``malloc_trim`` reclaimed 0.1 GiB of 24). The run OOM-killed at 52 GiB.

    A probe (``scripts/diag_exp074_memory.py``) established that neither loader leaks —
    both return to baseline after every load/free cycle, +1.10 GiB total across four —
    so this cache residency IS the memory, and spilling it is the fix rather than a
    bigger cgroup cap (the box has 62 GiB; the run wanted ~70).

    Access is strictly per-pair: stage 2 reads ``ft_cache[pid][hp]`` for all 108 hooks of
    one pid before moving on. So a 1-entry memo keeps exactly ONE pair resident (~91 MB)
    and every other pair lives on disk. Drop-in for the ``dict[str, dict[str, Any]]`` it
    replaces — only ``__setitem__``/``__getitem__``/``__contains__`` are ever used.
    """

    def __init__(self, root: Path, name: str) -> None:
        self._dir = root / name
        self._dir.mkdir(parents=True, exist_ok=True)
        self._memo_pid: str | None = None
        self._memo: dict[str, Any] | None = None

    def _path(self, pid: str) -> Path:
        return self._dir / f"{pid}.pt"

    def __setitem__(self, pid: str, tensors: dict[str, Any]) -> None:
        import torch  # pyright: ignore[reportMissingImports]

        torch.save(tensors, self._path(pid))
        # Memoize the just-written pair: stage 2 writes base_cache[pid] and then
        # immediately reads that same pid, so this avoids a pointless reload.
        self._memo_pid, self._memo = pid, tensors

    def __getitem__(self, pid: str) -> dict[str, Any]:
        if pid == self._memo_pid and self._memo is not None:
            return self._memo
        import torch  # pyright: ignore[reportMissingImports]

        tensors = torch.load(self._path(pid), map_location="cpu", weights_only=True)
        self._memo_pid, self._memo = pid, tensors
        return tensors

    def __contains__(self, pid: str) -> bool:
        return self._path(pid).is_file()

    def close(self) -> None:
        """Drop the memo and remove the spill directory (~9 GiB per cache)."""
        self._memo_pid = None
        self._memo = None
        shutil.rmtree(self._dir, ignore_errors=True)


def patched_logit_diff(handle: Any, prompt: str, hp: str, cached: Any) -> float:
    """logit_diff on ``prompt`` with ``hp`` overwritten by ``cached`` (cross-model).

    Cross-model activation patching is :func:`lab.interp.hooks.patch_activation`
    at the corresponding hook point with the *other* model's cached tensor. The
    driver guarantees cache alignment: identical chat-template string + Qwen3
    tokenizer for both models, so positions match and the cached ``[batch, seq,
    d_model]`` tensor drops in. GPU-guarded.
    """
    from lab.interp.hooks import patch_activation

    replacement = cached.to(handle.model.cfg.device)
    logits = handle.run_with_intervention(prompt, [patch_activation(hp, replacement)])
    row = logits[0, -1, :]
    return float(row[TOOL_CALL_TOKEN_ID].item() - row[NL_OPENER_TOKEN_ID].item())


# ===========================================================================
# PURE-NUMERIC localization statistics (real CPU code — unit-tested)
# ===========================================================================
def recovery_curve(patched_diffs: list[float], base_diff: float, gap: float) -> list[float]:
    """Per-layer single-site recovery ``r_L``, clipped at 0 below.

    ``r_L = (logit_diff(base + ft_activation@L) - logit_diff_base) / gap``,
    then ``max(r_L, 0)`` (a site that hurts recovers 0). ``patched_diffs[L]`` is
    the patched logit_diff at layer L. Returns ``r_L^+`` (length == n_layers).
    A non-positive ``gap`` yields an all-zero curve (nothing to localize).
    """
    if gap <= 0.0:
        return [0.0 for _ in patched_diffs]
    return [max((pd - base_diff) / gap, 0.0) for pd in patched_diffs]


def localization(r_plus: list[float], top_k: int = TOP_K_LAYERS) -> dict[str, float]:
    """H1 statistics from a recovery curve ``r_plus`` (already clipped ≥ 0).

    Returns ``mass`` (M = Σ r_L^+), ``loc_frac`` (fraction of M in the top-``k``
    layers by ``r_L^+``), and ``band_width_80`` (width of the smallest contiguous
    layer band capturing ≥ 80% of M; ``n_layers`` if M == 0). A diffuse curve has
    ``loc_frac ≈ top_k/n_layers`` (e.g. 9/36 = 0.25); a localized one ≈ 1.
    """
    n = len(r_plus)
    mass = float(sum(r_plus))
    if mass <= 0.0:
        return {"mass": 0.0, "loc_frac": 0.0, "band_width_80": float(n)}
    top = sorted(r_plus, reverse=True)[:top_k]
    loc_frac = float(sum(top) / mass)
    band_width_80 = float(_smallest_band_covering(r_plus, mass, 0.80))
    return {"mass": mass, "loc_frac": loc_frac, "band_width_80": band_width_80}


def _smallest_band_covering(r_plus: list[float], mass: float, frac: float) -> int:
    """Width of the smallest CONTIGUOUS layer window with ≥ ``frac``·mass."""
    n = len(r_plus)
    target = frac * mass
    best = n
    for start in range(n):
        acc = 0.0
        for end in range(start, n):
            acc += r_plus[end]
            if acc >= target:
                best = min(best, end - start + 1)
                break
    return best


def mlp_share(mass_mlp: float, mass_attn: float) -> float:
    """H2 component attribution: ``M_mlp / (M_mlp + M_attn)``.

    Returns 0.5 when both masses are ~0 (no attribution signal — undefined but
    non-crashing). ``≥ 0.55`` is the pre-registered directional prediction.
    """
    denom = mass_mlp + mass_attn
    if denom <= 0.0:
        return 0.5
    return float(mass_mlp / denom)


def spearman_consistency(r_suf: list[float], r_nec: list[float]) -> float:
    """H3 Spearman rank correlation between sufficiency and necessity curves.

    Returns ``rho in [-1, 1]`` over the ``n_layers`` per-layer values. Uses
    ``scipy.stats.spearmanr``; a degenerate (constant) input yields 0.0 (NaN rho
    is coerced to 0 — no rank information).
    """
    import warnings

    from scipy.stats import (  # type: ignore[import-untyped]
        spearmanr,
    )

    if len(r_suf) != len(r_nec):
        raise ValueError("sufficiency/necessity curves differ in length")
    with warnings.catch_warnings():
        # A constant curve (e.g. an all-zero recovery) has no rank information;
        # scipy warns and returns NaN, which we coerce to 0.0 below.
        warnings.simplefilter("ignore")
        rho = spearmanr(r_suf, r_nec).correlation  # pyright: ignore[reportAttributeAccessIssue]
    if rho is None or math.isnan(rho):
        return 0.0
    return float(rho)


def tost_equivalence(ci_lo: float, ci_hi: float, margin: float = H4_EQUIV_MARGIN) -> bool:
    """H4 TOST-style equivalence: is the whole CI within ``[-margin, +margin]``?

    Pre-reg H4: the ``gap_nontool`` CI must sit inside ``[-0.10, +0.10]`` logits
    (the LN-floor equivalence convention F-044 established) — confirms the
    non-tool control is null.
    """
    return (ci_lo >= -margin) and (ci_hi <= margin)


def softmax_prob(logits: list[float], token_id: int) -> float:
    """Numerically-stable full-vocab softmax probability of one ``token_id``.

    The pure-numeric twin of :func:`tool_call_prob` (unit-tested on fabricated
    logits): ``p = exp(logit[token] - LSE)`` with ``LSE = logsumexp(logits)`` via
    the standard max-shift. This is the operation that defines the amended
    behavioral H4 statistic ``Δp = p_FT(t_tc) - p_base(t_tc)`` — a proper
    normaliser over the whole vocab, which is what removes the per-model
    logit-scale confound (a two-token contrast or a log-prob difference does
    not). ``token_id`` indexes ``logits``.
    """
    if not logits:
        raise ValueError("empty logits")
    if not (0 <= token_id < len(logits)):
        raise ValueError(f"token_id {token_id} out of range for vocab {len(logits)}")
    m = max(logits)
    denom = sum(math.exp(x - m) for x in logits)
    return float(math.exp(logits[token_id] - m) / denom)


def bootstrap_ci(values: list[float], b: int, rng: random.Random) -> tuple[float, float, float]:
    """Mean + percentile bootstrap 95% CI (2.5/97.5) of ``values``.

    Used both for the within-seed paired bootstrap over 96 pairs (B=5000) and
    for the seed-level CI over the 8 per-seed replicates.
    """
    if not values:
        return (0.0, 0.0, 0.0)
    n = len(values)
    mean = float(sum(values) / n)
    if n == 1 or b <= 0:
        return (mean, mean, mean)
    boots: list[float] = []
    for _ in range(b):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        boots.append(sum(sample) / n)
    boots.sort()
    lo = boots[max(0, int(0.025 * b) - 1)]
    hi = boots[min(b - 1, int(0.975 * b))]
    return (mean, float(lo), float(hi))


def evaluate_hypotheses(
    per_seed: dict[str, list[float]], b: int, rng: random.Random
) -> dict[str, Any]:
    """Aggregate per-seed statistics into the H1/H2/H3/H4 verdicts.

    ``per_seed`` carries one value per seed for each of ``loc_frac``,
    ``mlp_share``, ``rho`` (sufficiency/necessity), ``gap_nontool_ci_lo`` /
    ``gap_nontool_ci_hi`` (the non-tool control CI bounds, seed-averaged for the
    raw-logit TOST) and — under the 2026-07-14 amendment — ``dp_nontool`` (one
    per-seed mean tool-call-probability delta ``Δp`` on the control prompts).
    Seed-level statistic is the mean over seeds with a bootstrap CI over the 8
    replicates (pre-reg §Statistics level 1).

    H4 GATE (amended): when ``dp_nontool`` is present the gate is the BEHAVIORAL
    ``|Δp| ≤ DP_EQUIV_MARGIN`` (§Amendment 2026-07-14 §2) and the raw
    ``gap_nontool`` TOST is retained as a REPORTED (non-gated) continuity
    statistic. When ``dp_nontool`` is absent (legacy/synthetic callers) the gate
    falls back to the original raw-logit ``gap_nontool`` TOST.
    """
    loc_mean, loc_lo, loc_hi = bootstrap_ci(per_seed["loc_frac"], b, rng)
    mlp_mean, mlp_lo, mlp_hi = bootstrap_ci(per_seed["mlp_share"], b, rng)
    rho_mean, rho_lo, rho_hi = bootstrap_ci(per_seed["rho"], b, rng)
    gap_lo_mean, _, _ = bootstrap_ci(per_seed["gap_nontool_ci_lo"], b, rng)
    gap_hi_mean, _, _ = bootstrap_ci(per_seed["gap_nontool_ci_hi"], b, rng)
    gap_pass = tost_equivalence(gap_lo_mean, gap_hi_mean, H4_EQUIV_MARGIN)

    # H1 — localization (headline gate).
    h1 = bool(loc_mean >= 0.80 and loc_lo >= 0.60)
    # H2 — component attribution (reported, not gated).
    if mlp_lo >= 0.55:
        h2 = "CONFIRMED"
    elif mlp_hi < 0.55:
        h2 = "CONTRADICTED"
    else:
        h2 = "NULL"
    # H3 — sufficiency/necessity consistency (gate).
    h3 = bool(rho_mean >= 0.5 and rho_lo > 0.0)

    # H4 — specificity control (gate). The raw-logit ``gap_nontool`` TOST is
    # always reported; the amended behavioral ``Δp`` gate (below) supersedes it
    # for the actual gate when the grid supplied ``dp_nontool``.
    h4_block: dict[str, Any] = {
        "gap_nontool_ci_lo": gap_lo_mean,
        "gap_nontool_ci_hi": gap_hi_mean,
        "margin": H4_EQUIV_MARGIN,
        "gap_nontool_pass": gap_pass,
    }
    dp_vals = [float(v) for v in per_seed.get("dp_nontool", [])]
    if dp_vals:
        dp_mean, dp_lo, dp_hi = bootstrap_ci(dp_vals, b, rng)
        dp_pass = tost_equivalence(dp_lo, dp_hi, DP_EQUIV_MARGIN)
        h4_block.update(
            {
                "dp_nontool": dp_mean,
                "dp_ci_lo": dp_lo,
                "dp_ci_hi": dp_hi,
                "dp_margin": DP_EQUIV_MARGIN,
                "dp_pass": dp_pass,
                "gated_on": "dp",
                "pass": dp_pass,
            }
        )
        h4 = dp_pass
    else:
        h4_block.update({"gated_on": "gap_nontool", "pass": gap_pass})
        h4 = gap_pass

    overall = "PASS" if (h1 and h3 and h4) else "FAIL"
    if not h1 and h3 and h4:
        outcome = "DIFFUSE-NULL"  # instrument + control sound, no localization
    elif overall == "PASS":
        outcome = "LOCALIZED-PASS"
    else:
        outcome = "INCONCLUSIVE"

    return {
        "h1_loc_frac": {"mean": loc_mean, "ci_lo": loc_lo, "ci_hi": loc_hi, "pass": h1},
        "h2_mlp_share": {"mean": mlp_mean, "ci_lo": mlp_lo, "ci_hi": mlp_hi, "verdict": h2},
        "h3_rho": {"mean": rho_mean, "ci_lo": rho_lo, "ci_hi": rho_hi, "pass": h3},
        "h4_specificity": h4_block,
        "overall_verdict": overall,
        "outcome": outcome,
    }


# ===========================================================================
# GPU grid orchestration (staged single-model load — GPU-guarded)
# ===========================================================================
def run_grid(args: argparse.Namespace, exp_run: Any, bar: Any) -> dict[str, Any]:
    """Staged cross-model patch grid (pre-reg §Memory budget). GPU-guarded.

    Only one model is GPU-resident at a time; source activations are cached on
    CPU and patched into the other model's forward:

      1. Cache FT — record ``logit_diff_FT`` + cache FT activations, unload.
      2. Sufficiency (FT→base) — load base, record ``logit_diff_base``, patch FT
         activations per layer/component into base's forward; also cache base
         activations for step 3; unload.
      3. Necessity (base→FT) — load FT, patch base activations into FT's forward
         per layer/component; unload.

    Then compute the per-seed localization statistics and the H1-H4 verdicts.
    NOT executed at author time (needs the 3080 Ti). ``gpu_lease.wait_for_gpu_free``
    is called before each model load.

    STRICT SINGLE-MODEL-RESIDENT: each stage loads exactly one 4B model inside a
    ``with`` block (the handle drops its model ref on ``__exit__``); the
    ``_release()`` teardown then forces ``gc.collect`` + ``empty_cache`` before
    the next ``gpu_lease.wait_for_gpu_free`` so the previous model's weights are
    fully reclaimed before the next load — base and FT are never co-resident.
    """
    import ctypes
    import gc
    from contextlib import suppress

    import torch  # pyright: ignore[reportMissingImports]
    from transformers import AutoTokenizer  # pyright: ignore[reportMissingImports]

    def _rss_gb() -> float:
        """Resident set size in GiB — the number cgroup memory accounting acts on."""
        try:
            with open("/proc/self/statm") as fh:
                return int(fh.read().split()[1]) * 4096 / 1024**3
        except (OSError, IndexError, ValueError):
            return -1.0

    def _release() -> None:
        """Reclaim the just-unloaded model between stages.

        gc first (drops HookedTransformer + any cycle-held CUDA tensors), then the
        CUDA caching allocator, then — the part that was missing — return glibc's
        freed HOST arenas to the OS.

        Why malloc_trim (2026-07-20): the handle drops its model ref and gc frees the
        objects, but glibc keeps the freed arenas, so RSS never fell between stages:
        ~11 -> 27.7 -> 44 GiB, one 4B model's worth per stage. cgroup accounting reads
        RSS, so the run climbed into MemoryHigh and the kernel throttled it into a
        D-state crawl (18% CPU, GPU idle, zero progress) rather than finishing. GPU
        memory was never the problem; host memory that was free-but-unreturned was.
        Best-effort: a no-op on a non-glibc libc.
        """
        before = _rss_gb()
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        with suppress(OSError, AttributeError):
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        print(f"  [_release] RSS {before:.1f} -> {_rss_gb():.1f} GiB", flush=True)

    device = _require_cuda(args.allow_cpu)
    layers = list(range(N_LAYERS))
    components = COMPONENTS
    tokenizer = AutoTokenizer.from_pretrained(str(BASE_HF_PATH))

    bank = load_bank()
    # Full working set of tool-requiring + matched non-tool prompts, per pair id.
    # (Seeds resample subsets of the bank; we compute the grid over the union of
    # all pairs drawn across seeds so no forward pass is repeated.)
    seeds = list(args.seeds)
    n_pairs = args.n_pairs
    if args.limit is not None:
        n_pairs = min(n_pairs, args.limit)

    # Per-seed draws; the union is the set of pairs that actually need a forward.
    seed_draws = {s: stratified_draw(bank, n_pairs, s) for s in seeds}
    used_ids: dict[str, dict[str, str]] = {}
    for draw in seed_draws.values():
        for p in draw:
            used_ids[p["id"]] = p
    pairs = list(used_ids.values())
    # Grid size (for reference): pairs x layers x components x 2 directions,
    # plus the two cache/baseline passes over the pairs.
    _ = len(pairs) * len(layers) * len(components) * 2 + len(pairs) * 2

    # --- Stage 1: cache FT + logit_diff_FT --------------------------------
    # Disk-spilled: holding all 96 pairs in RAM was 8.6 GiB per cache (17.1 GiB with
    # both live) and OOM-killed the run at 52 GiB. See SpilledPairCache.
    spill_root = args.out / "_cache-spill"
    ft_cache = SpilledPairCache(spill_root, "ft")
    ft_diff: dict[str, float] = {}
    ft_diff_nontool: dict[str, float] = {}
    # Amended behavioral H4 (2026-07-14 §2): p_FT(<tool_call>) on the control
    # (non-tool) prompt, full-vocab softmax at the first-gen position.
    ft_ptc_nontool: dict[str, float] = {}
    done = 0
    # ``torch.no_grad()`` around every grid forward: the grid is pure inference
    # (never calls .backward), but TransformerLens' forward / run_with_cache /
    # run_with_hooks do NOT disable autograd, so each forward otherwise builds
    # and holds a full backward graph (per-layer saved intermediates across all
    # 36 layers) on the GPU alongside the ~10.26 GiB fp16 weights. Dropping that
    # graph is strictly behavior-preserving — no_grad changes no forward value,
    # logits are byte-identical — and reclaims the dominant slice of the forward
    # peak that pushes this 11.63 GiB card ~20-48 MiB over. Scoped to the model
    # stages only; the pure-numeric aggregation below is unaffected.
    with torch.no_grad(), load_ft_handle(device) as ft:
        for p in pairs:
            tool_prompt = build_prompt(tokenizer, p["tool_prompt"], with_tool=True)
            nontool_prompt = build_prompt(tokenizer, p["nontool_prompt"], with_tool=False)
            ft_cache[p["id"]] = cache_activations(ft, tool_prompt, layers, components)
            ft_diff[p["id"]] = logit_diff(ft, tool_prompt)
            ft_diff_nontool[p["id"]] = logit_diff(ft, nontool_prompt)
            ft_ptc_nontool[p["id"]] = tool_call_prob(ft, nontool_prompt)
            done += 1
            bar.update(done, message=f"cache FT {p['id']}")
    _release()  # FT fully reclaimed before base loads (never co-resident)

    # --- Stage 2: base baseline + cache base + sufficiency patch ----------
    base_cache = SpilledPairCache(spill_root, "base")
    base_diff: dict[str, float] = {}
    base_diff_nontool: dict[str, float] = {}
    base_ptc_nontool: dict[str, float] = {}  # p_base(<tool_call>) on control (amended H4)
    # suf[id][component][layer] = patched logit_diff (base + ft_activation@L)
    suf: dict[str, dict[str, list[float]]] = {}
    with torch.no_grad(), load_base_handle(device) as base:
        for p in pairs:
            pid = p["id"]
            tool_prompt = build_prompt(tokenizer, p["tool_prompt"], with_tool=True)
            nontool_prompt = build_prompt(tokenizer, p["nontool_prompt"], with_tool=False)
            base_cache[pid] = cache_activations(base, tool_prompt, layers, components)
            base_diff[pid] = logit_diff(base, tool_prompt)
            base_diff_nontool[pid] = logit_diff(base, nontool_prompt)
            base_ptc_nontool[pid] = tool_call_prob(base, nontool_prompt)
            done += 1
            bar.update(done, message=f"base baseline {pid}")
            suf[pid] = {c: [] for c in components}
            for c in components:
                for layer in layers:
                    hp = hook_point(layer, c)
                    pd = patched_logit_diff(base, tool_prompt, hp, ft_cache[pid][hp])
                    suf[pid][c].append(pd)
                    done += 1
                    bar.update(done, message=f"suf {pid} {c} L{layer}")
    _release()  # base fully reclaimed before FT reloads (never co-resident)

    # --- Stage 3: necessity (base activations patched into FT) ------------
    nec: dict[str, dict[str, list[float]]] = {}
    with torch.no_grad(), load_ft_handle(device) as ft:
        for p in pairs:
            pid = p["id"]
            tool_prompt = build_prompt(tokenizer, p["tool_prompt"], with_tool=True)
            nec[pid] = {c: [] for c in components}
            for c in components:
                for layer in layers:
                    hp = hook_point(layer, c)
                    pd = patched_logit_diff(ft, tool_prompt, hp, base_cache[pid][hp])
                    nec[pid][c].append(pd)
                    done += 1
                    bar.update(done, message=f"nec {pid} {c} L{layer}")
    _release()  # FT fully reclaimed after the last stage
    ft_cache.close()  # ~9 GiB of spilled activations, no longer needed
    base_cache.close()

    # --- Per-cell persistence + per-seed statistics -----------------------
    per_seed: dict[str, list[float]] = {
        "loc_frac": [],
        "mlp_share": [],
        "rho": [],
        "gap_nontool_ci_lo": [],
        "gap_nontool_ci_hi": [],
        "dp_nontool": [],  # amended behavioral H4: per-seed mean Δp on control
    }
    for s in seeds:
        draw = seed_draws[s]
        rng = random.Random(SEED_BASE + s)
        # Average recovery curves over this seed's pairs, per component.
        curves_suf: dict[str, list[list[float]]] = {c: [] for c in components}
        curves_nec_primary: list[list[float]] = []
        gaps_nontool: list[float] = []
        dps_nontool: list[float] = []  # Δp = p_FT(t_tc) - p_base(t_tc) per control pair
        for p in draw:
            pid = p["id"]
            gap = ft_diff[pid] - base_diff[pid]
            gaps_nontool.append(ft_diff_nontool[pid] - base_diff_nontool[pid])
            dp = ft_ptc_nontool[pid] - base_ptc_nontool[pid]
            dps_nontool.append(dp)
            for c in components:
                r = recovery_curve(suf[pid][c], base_diff[pid], gap)
                curves_suf[c].append(r)
            # necessity recovery (fraction of gap closed injecting base into FT).
            nec_gap = ft_diff[pid] - base_diff[pid]
            r_nec = recovery_curve(
                [ft_diff[pid] - v for v in nec[pid][PRIMARY_COMPONENT]],
                0.0,
                nec_gap,
            )
            curves_nec_primary.append(r_nec)
            exp_run.record_cell(
                {
                    "task_slug": pid,
                    "category": p["category"],
                    "seed": s,
                    "verified": bool(gap > 0.0),
                    "status": "ok",
                    "gap": gap,
                    "logit_diff_ft": ft_diff[pid],
                    "logit_diff_base": base_diff[pid],
                    "gap_nontool": ft_diff_nontool[pid] - base_diff_nontool[pid],
                    # Amended behavioral H4 (2026-07-14 §2) — persisted per cell so
                    # a future re-read can recompute Δp offline (the raw trace never
                    # carried p(<tool_call>)).
                    "ptc_nontool_ft": ft_ptc_nontool[pid],
                    "ptc_nontool_base": base_ptc_nontool[pid],
                    "dp_nontool": dp,
                }
            )
        # Mean curve per component over the seed's pairs.
        mean_suf = {c: _mean_curve(curves_suf[c]) for c in components}
        mean_nec = _mean_curve(curves_nec_primary)
        loc = localization(mean_suf[PRIMARY_COMPONENT])
        m_mlp = float(sum(mean_suf["mlp_out"]))
        m_attn = float(sum(mean_suf["attn_out"]))
        per_seed["loc_frac"].append(loc["loc_frac"])
        per_seed["mlp_share"].append(mlp_share(m_mlp, m_attn))
        per_seed["rho"].append(spearman_consistency(mean_suf[PRIMARY_COMPONENT], mean_nec))
        _, g_lo, g_hi = bootstrap_ci(gaps_nontool, args.bootstrap_b, rng)
        per_seed["gap_nontool_ci_lo"].append(g_lo)
        per_seed["gap_nontool_ci_hi"].append(g_hi)
        # Amended behavioral H4: this seed's mean Δp over its control pairs.
        per_seed["dp_nontool"].append(sum(dps_nontool) / len(dps_nontool) if dps_nontool else 0.0)

    verdicts = evaluate_hypotheses(per_seed, args.bootstrap_b, random.Random(SEED_BASE))
    return {"per_seed": per_seed, **verdicts, "n_pairs_used": len(pairs), "seeds": seeds}


def _mean_curve(curves: list[list[float]]) -> list[float]:
    """Element-wise mean of equal-length per-layer curves."""
    if not curves:
        return [0.0] * N_LAYERS
    n = len(curves)
    width = len(curves[0])
    return [float(sum(c[i] for c in curves) / n) for i in range(width)]


# ===========================================================================
# Dry-run (numeric-path smoke — NOT the production path; default OFF)
# ===========================================================================
def _dry_run_grid(args: argparse.Namespace, exp_run: Any, bar: Any) -> dict[str, Any]:
    """Exercise ExpRun/labjobs wiring + the numeric stats on SYNTHETIC effects.

    No model is loaded. Explicitly opt-in (``--dry-run``); the production grid is
    :func:`run_grid`. Used to smoke the persistence/observability wiring and the
    aggregation without the GPU.
    """
    rng = random.Random(SEED_BASE)
    per_seed: dict[str, list[float]] = {
        "loc_frac": [],
        "mlp_share": [],
        "rho": [],
        "gap_nontool_ci_lo": [],
        "gap_nontool_ci_hi": [],
        "dp_nontool": [],
    }
    seeds = list(args.seeds)
    for i, s in enumerate(seeds, start=1):
        # A synthetic "localized" recovery curve peaked mid-stack.
        peak = 18
        r = [max(1.0 - abs(layer - peak) / 4.0, 0.0) for layer in range(N_LAYERS)]
        loc = localization(r)
        per_seed["loc_frac"].append(loc["loc_frac"])
        per_seed["mlp_share"].append(0.6)
        per_seed["rho"].append(0.8)
        per_seed["gap_nontool_ci_lo"].append(-0.03)
        per_seed["gap_nontool_ci_hi"].append(0.04)
        per_seed["dp_nontool"].append(1e-11)  # behaviorally null control (|Δp| ≤ 1e-6)
        exp_run.record_cell(
            {
                "task_slug": f"synthetic-seed-{s}",
                "category": "dry-run",
                "seed": s,
                "verified": True,
                "status": "ok",
                "loc_frac": loc["loc_frac"],
            }
        )
        bar.update(i, message=f"dry-run seed {s}")
    verdicts = evaluate_hypotheses(per_seed, args.bootstrap_b, rng)
    return {"per_seed": per_seed, **verdicts, "n_pairs_used": 0, "seeds": seeds, "dry_run": True}


def main(argv: list[str] | None = None) -> int:
    from lab.platform.exp_persistence import ExpRun
    from lab.platform.labjobs import Job

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT_DIR)
    p.add_argument("--n-pairs", type=int, default=DEFAULT_N_PAIRS, dest="n_pairs")
    p.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_SEEDS))
    p.add_argument("--bootstrap-B", type=int, default=DEFAULT_BOOTSTRAP_B, dest="bootstrap_b")
    p.add_argument("--limit", type=int, default=None, help="cap #pairs (smoke knob)")
    p.add_argument(
        "--allow-cpu",
        action="store_true",
        help="permit CPU device (tiny smoke only; the 4B grid needs GPU)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="numeric-path smoke on synthetic effects; loads NO model (opt-in only)",
    )
    args = p.parse_args(argv)

    out_dir = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    result_path = out_dir / "mech-diff-result.json"

    mode = "dry-run" if args.dry_run else "grid"
    job = Job(f"EXP-074 toolcall FT mech-diff ({mode}) n_pairs={args.n_pairs}")
    job.__enter__()
    n_pairs = args.n_pairs if args.limit is None else min(args.n_pairs, args.limit)
    # Upper bound for the bar; run_grid resets total precisely once pairs known.
    bar = job.bar("cells", total=max(1, n_pairs * N_LAYERS * len(COMPONENTS) * 2))

    exp_run = ExpRun(
        exp_slug="EXP-074",
        out_dir=out_dir,
        run_label=f"toolcall FT mech-diff ({mode}) n_pairs={n_pairs}",
        params={
            "base_model": str(BASE_HF_PATH),
            "ft_model": str(FT_MERGED_PATH),
            "tl_name": BASE_TL_NAME,
            "t_tc": TOOL_CALL_TOKEN_ID,
            "t_nl": NL_OPENER_TOKEN_ID,
            "n_pairs": n_pairs,
            "seeds": list(args.seeds),
            "components": list(COMPONENTS),
            "n_layers": N_LAYERS,
            "top_k_layers": TOP_K_LAYERS,
            "bootstrap_B": args.bootstrap_b,
            "h4_equiv_margin": H4_EQUIV_MARGIN,
            "pre_reg": PRE_REG,
            "mode": mode,
            # Amendment item 1 provenance: which residual basis H1/H2 were
            # measured in. "folded-ln-bf16" is the registered scale-matched path
            # (EXP074_FOLDED_LN=1); "unfolded-fp16" is the box-safety default.
            "basis": (
                "folded-ln-bf16" if os.environ.get("EXP074_FOLDED_LN") == "1" else "unfolded-fp16"
            ),
        },
    )

    t0 = time.monotonic()
    with exp_run:
        if args.dry_run:
            payload = _dry_run_grid(args, exp_run, bar)
        else:
            payload = run_grid(args, exp_run, bar)
        payload.update(
            {
                "pre_reg": PRE_REG,
                "run_id": exp_run.run_id,
                "trace_path": str(exp_run.trace_path),
                "wall_seconds": time.monotonic() - t0,
                "t_tc": TOOL_CALL_TOKEN_ID,
                "t_nl": NL_OPENER_TOKEN_ID,
            }
        )
        exp_run.write_final_to(result_path, payload)
        exp_run.log_metric("h1_loc_frac_mean", payload["h1_loc_frac"]["mean"])
        exp_run.log_metric("h3_rho_mean", payload["h3_rho"]["mean"])
        exp_run.set_tag("exp_slug", "EXP-074")
        exp_run.set_tag("overall_verdict", payload["overall_verdict"])
        exp_run.set_tag("outcome", payload["outcome"])

    job.log(f"outcome={payload['outcome']} verdict={payload['overall_verdict']}")
    job.__exit__(None, None, None)
    print(
        json.dumps(
            {
                "overall_verdict": payload["overall_verdict"],
                "outcome": payload["outcome"],
                "h1_loc_frac": payload["h1_loc_frac"],
                "h3_rho": payload["h3_rho"],
                "h4_specificity": payload["h4_specificity"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
