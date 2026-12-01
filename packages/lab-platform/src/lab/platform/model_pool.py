# LAB_COMPLETION_EXEMPT: model-pool infrastructure (pre-existing, predates ADR-035).
"""Pipeline-aware model lifecycle for the lab.

Sits between sweep-cell / agent-turn orchestration and the llama-swap
proxy on port 8080. Owns three responsibilities:

  1. **Pre-flight pass**: when a pipeline plan is declared, warm the OS
     page cache so the next real load hits DDR5 (~0.5-2s) instead of NVMe
     (~8-15s). Per research: "first cell of a sweep is 10-30x slower than
     subsequent" is fixable.

     Only the *first* model of the plan gets a full VRAM load+evict (which
     both warms its page cache and smoke-validates the lane). Every
     remaining model is warmed at the *file* level only — ``posix_fadvise``
     WILLNEED plus a chunked read-through of its GGUF — with NO VRAM load.
     A full load+evict per model serialised on the single GPU and paid a
     CUDA-context + graph-capture tax N times just to populate a cache the
     kernel can fill straight off disk; file-level warming gets the same
     DDR5 residency without touching the GPU (2026-07-10 perf review).

  2. **Predictive load**: on `step_complete(step_n)`, fire-and-forget a
     warm request for the first model of `step_{n+1}`. By the time the
     caller is ready for that step the model is already in VRAM.

  3. **Explicit teardown**: walks the plan and asks llama-swap to evict
     every model the pipeline declared. Without this we wait for the
     per-model TTL (default 600s) before the slot frees up.

llama-swap API (verified 2026-05-27 against v217):

  * ``GET  /v1/models``               — model registry
  * ``GET  /running``                 — list of currently-loaded models
  * ``POST /api/models/unload``       — unload all models
  * ``POST /api/models/unload/:id``   — unload a single model
  * ``POST /v1/chat/completions``     — OpenAI-compatible inference,
                                        triggers an auto-load if the model
                                        isn't already up

Network failures must never bubble into the caller. The pool is an
optimization layer, not a critical path — a swap-side hiccup must
degrade gracefully (the actual inference call later in the pipeline
will trigger the load anyway, just paying the cold-cache penalty).
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from lab.observability.log import get_logger

log = get_logger(__name__)


# --------------------------------------------------------------------------
# Plan data classes
# --------------------------------------------------------------------------


class PipelineStep(BaseModel):
    """One step in a pipeline plan.

    A step is the unit of "we will need these model_ids loaded around the
    same time". The sweep maps a step to a cell; the agent maps a step to
    a turn. Multiple models in one step is the embedder+reranker+LLM
    pattern that fires when a RAG-enabled tool runs.
    """

    name: str
    models: list[str] = Field(
        default_factory=list,
        description="litellm_ids needed in this step (registered in llama-swap).",
    )
    duration_estimate_s: float | None = Field(
        default=None,
        description=(
            "Optional hint for the predictive loader: if we're confident "
            "this step will run >= N seconds, the predictive load of "
            "step+1 has time to finish before the caller needs it."
        ),
    )


class PipelineModelPlan(BaseModel):
    """A declarative description of which models a pipeline touches.

    Declared once by the sweep runner per cell (or the agent solver per
    turn-batch), consumed by :class:`ModelPool` to pre-flight + predict-
    load + tear down. The plan is immutable for the lifetime of the
    pipeline — re-declare for a new cell.
    """

    pipeline_id: str
    steps: list[PipelineStep] = Field(default_factory=list)

    def unique_models(self) -> list[str]:
        """Stable, de-duplicated list of every model_id mentioned in the plan."""

        seen: set[str] = set()
        out: list[str] = []
        for step in self.steps:
            for m in step.models:
                if m not in seen:
                    seen.add(m)
                    out.append(m)
        return out


# --------------------------------------------------------------------------
# HTTP helpers
# --------------------------------------------------------------------------


_PREFLIGHT_TIMEOUT_S = 30.0
"""Wall-time cap on a single pre-flight completion call.

Pre-flight is bounded by NVMe read speed; a 22 GB GGUF on a fast PCIe Gen4
NVMe finishes in ~3-6s. 30s gives plenty of slack for slow disks without
letting a stuck model hold up sweep start indefinitely.
"""


_UNLOAD_TIMEOUT_S = 10.0
"""Wall-time cap on llama-swap unload calls. Should be near-instant."""


_PREDICTIVE_TIMEOUT_S = 30.0
"""Wall-time cap on a predictive (fire-and-forget) load. Same as pre-flight."""


_PAGECACHE_CHUNK_BYTES = 8 * 1024 * 1024
"""Read-through chunk size when warming a GGUF into the page cache (8 MiB).

Large enough to keep syscall overhead negligible on a multi-GB file, small
enough not to spike RSS (the bytes are dropped immediately — only the kernel
page cache is populated, which is the whole point).
"""


_MODEL_FLAG_RE = re.compile(r"--model[= \t]+(\S+\.gguf)")
"""Extracts the GGUF path from a llama-server ``cmd`` line.

Handles both ``--model /x.gguf`` and ``--model=/x.gguf``. Ollama-proxy and
container (SGLang) lanes have no ``--model *.gguf`` token, so they're skipped
— they aren't page-cache-warmable at the GGUF level anyway.
"""

_MACRO_REF_RE = re.compile(r"\$\{(\w+)\}")
"""Matches a ``${NAME}`` macro reference inside a llama-swap cmd string."""


def _default_llama_swap_config_path() -> Path | None:
    """Best-effort path to the live llama-swap config, or None.

    Derived from ``lab.core.settings`` when importable; the import is lazy and
    guarded so :mod:`lab.platform` never hard-depends on a resolvable
    settings environment (unit tests, PG-less paths, other zones).
    """

    try:
        from lab.core.settings import get_settings  # local import: optional dep

        return Path(get_settings().code_root) / "conf" / "serving" / "llama-swap.yaml"
    except Exception:
        return None


def resolve_gguf_paths(config_path: str | Path) -> dict[str, str]:
    """Parse a llama-swap config and map each model_id → its GGUF path.

    Expands ``${MACRO}`` references (e.g. ``${MODELS_DIR}``) from the config's
    ``macros`` block, then pulls the ``--model <path>.gguf`` token out of each
    model's ``cmd``. Models without a GGUF (Ollama proxies, SGLang container
    lanes, the reranker proxy) are omitted.

    Returns an empty dict on any parse/read failure — the caller degrades to
    "no file-level warming", which only costs a colder first real load.
    """

    try:
        import yaml  # local import: keep module import light

        text = Path(config_path).read_text()
        doc = yaml.safe_load(text) or {}
    except Exception as exc:  # unreadable / malformed config — degrade
        log.debug("model_pool_gguf_resolve_failed", path=str(config_path), error=str(exc))
        return {}

    macros = doc.get("macros") or {}

    def _expand(value: str) -> str:
        # Single pass is enough: macros here don't nest macro refs.
        return _MACRO_REF_RE.sub(lambda m: str(macros.get(m.group(1), m.group(0))), value)

    out: dict[str, str] = {}
    for model_id, spec in (doc.get("models") or {}).items():
        if not isinstance(spec, dict):
            continue
        cmd = spec.get("cmd")
        if not isinstance(cmd, str):
            continue
        match = _MODEL_FLAG_RE.search(_expand(cmd))
        if match:
            out[str(model_id)] = match.group(1)
    return out


def _preflight_body(model_id: str) -> dict[str, Any]:
    """Minimal /v1/chat/completions body — pure load trigger, no real generation.

    ``max_tokens=1`` keeps the actual decode cheap; ``keep_alive=0`` ensures
    llama-swap (and any underlying Ollama) doesn't pin the model in VRAM
    against our explicit-eviction discipline.
    """

    return {
        "model": model_id,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
        "temperature": 0.0,
        # The Ollama backend behind llama-swap reads keep_alive — set it
        # to 0 so we own the eviction. llama-server ignores it (it has
        # its own TTL machinery, and llama-swap's group rules take over).
        "keep_alive": 0,
    }


# --------------------------------------------------------------------------
# ModelPool
# --------------------------------------------------------------------------


class ModelPool:
    """Client for llama-swap, scoped to one pipeline plan.

    Re-use a single :class:`ModelPool` per pipeline. Re-`declare()` for a
    new plan; the old plan's models are not auto-torn-down on
    re-declaration so callers can decide whether to keep them warm (e.g.
    same-model back-to-back cells should not evict between cells).
    """

    def __init__(
        self,
        llama_swap_url: str = "http://localhost:8080",
        *,
        llama_swap_config_path: str | Path | None = None,
    ) -> None:
        self._url = llama_swap_url.rstrip("/")
        # Source of GGUF paths for file-level page-cache warming. None → derive
        # from lab settings on first use. Resolution is cached + failure-soft.
        self._config_path: Path | None = (
            Path(llama_swap_config_path) if llama_swap_config_path is not None else None
        )
        self._gguf_cache: dict[str, str] | None = None
        self._plan: PipelineModelPlan | None = None
        self._step_index: dict[str, int] = {}
        self._lock = threading.Lock()
        self._predict_threads: list[threading.Thread] = []

    # ----- public API ------------------------------------------------------

    def declare(self, plan: PipelineModelPlan, *, preflight: bool = True) -> None:
        """Record the plan and (optionally) run the pre-flight pass.

        Pre-flight pass: for each unique model in the plan, fire one
        ``max_tokens=1`` completion against llama-swap to trigger a load,
        which:

          1. memory-maps the GGUF (kernel reads the bytes into the page
             cache as it builds the mapping; subsequent loads avoid the
             NVMe seek storm), and
          2. loads the model into VRAM.

        Then immediately ``POST /api/models/unload/:id`` so the VRAM is
        free for the cell's real work. Page cache stays warm.

        Network failures are logged and swallowed — caller is unaffected.

        ``preflight=False`` records the plan (so :meth:`teardown` knows what
        to evict) WITHOUT the load+evict round-trip. Use it for resident-batch
        backends (SGLang) where the model's ~5-min CUDA-graph capture must
        happen exactly once on the first real request and stay warm across the
        batch — a preflight load+evict would pay that cost twice (SGLang Phase 1
        M2). The first dispatched cell triggers the single resident load; the
        sweep calls ``teardown()`` once at the end to free the VRAM.
        """

        with self._lock:
            self._plan = plan
            self._step_index = {step.name: idx for idx, step in enumerate(plan.steps)}

        models = plan.unique_models()
        if not models:
            log.info(
                "model_pool_declare_empty",
                pipeline_id=plan.pipeline_id,
            )
            return

        log.info(
            "model_pool_declare",
            pipeline_id=plan.pipeline_id,
            steps=len(plan.steps),
            models=models,
            preflight=preflight,
        )

        if not preflight:
            return

        # First model: full VRAM load+evict — warms its page cache AND
        # smoke-validates the lane. Remaining models: file-level page-cache
        # warming only, no VRAM (avoids N serialised GPU load/evict cycles).
        first, *rest = models
        self._preflight_one(first)
        for model_id in rest:
            self._warm_page_cache_for(model_id)

    def step_start(self, step_name: str) -> None:
        """Mark the start of a step.

        Placeholder for future per-step timing / instrumentation. Today
        this is a no-op (the cell will trigger its own load on first
        inference call), but recording the boundary lets us add a "if
        the predictive load for THIS step hasn't completed yet, wait
        for it" race-resolution hook later without changing callers.
        """

        if step_name not in self._step_index:
            # Unknown step — log but don't fault. Useful while wiring.
            log.debug(
                "model_pool_step_start_unknown",
                step=step_name,
            )
            return
        log.debug("model_pool_step_start", step=step_name)

    def step_complete(self, step_name: str) -> None:
        """Mark the end of a step and fire the predictive load of step+1.

        Predictive load is fire-and-forget: a daemon thread sends one
        ``max_tokens=1`` warm request for the first model of the next
        step. If the caller proceeds before the load finishes, the
        caller's own inference will just block on the same load — no
        deadlock, no wasted work, just lost predictive value.
        """

        plan = self._plan
        if plan is None or not self._step_index:
            return

        idx = self._step_index.get(step_name)
        if idx is None:
            log.debug("model_pool_step_complete_unknown", step=step_name)
            return

        next_idx = idx + 1
        if next_idx >= len(plan.steps):
            log.debug("model_pool_step_complete_last", step=step_name)
            return

        next_step = plan.steps[next_idx]
        if not next_step.models:
            return

        # Predictive load targets the FIRST model of the next step. If a
        # step needs multiple models, the rest follow on demand.
        target = next_step.models[0]
        log.info(
            "model_pool_predictive_load",
            after_step=step_name,
            next_step=next_step.name,
            model=target,
        )

        t = threading.Thread(
            target=self._warm_one,
            args=(target,),
            name=f"model_pool_predict_{target}",
            daemon=True,
        )
        t.start()
        with self._lock:
            self._predict_threads.append(t)

    def teardown(self) -> None:
        """Evict every model the pipeline declared.

        Idempotent: a second call sees no plan models to evict and the
        llama-swap endpoint is a no-op on a model that isn't loaded.
        Network failures are logged and swallowed.

        Does NOT join in-flight predictive threads — they're daemons and
        the unload call below races them harmlessly (worst case: a
        predictive load completes after the unload and the model is up
        for a few more milliseconds; the next teardown / TTL catches it).
        """

        plan = self._plan
        if plan is None:
            return

        models = plan.unique_models()
        if not models:
            return

        log.info(
            "model_pool_teardown",
            pipeline_id=plan.pipeline_id,
            models=models,
        )
        for model_id in models:
            self._unload_one(model_id)

    # ----- internals -------------------------------------------------------

    def _preflight_one(self, model_id: str) -> None:
        """Fire one max_tokens=1 completion then evict. Failures are swallowed."""

        try:
            with httpx.Client(timeout=_PREFLIGHT_TIMEOUT_S) as client:
                resp = client.post(
                    f"{self._url}/v1/chat/completions",
                    json=_preflight_body(model_id),
                )
                resp.raise_for_status()
            log.debug("model_pool_preflight_ok", model=model_id)
        except Exception as exc:
            log.warning(
                "model_pool_preflight_failed",
                model=model_id,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return
        # Pre-flight succeeded — evict so VRAM is available for the real load.
        self._unload_one(model_id)

    def _gguf_paths(self) -> dict[str, str]:
        """Lazily resolve + cache the model_id → GGUF path map. Never raises."""

        if self._gguf_cache is None:
            config_path = self._config_path or _default_llama_swap_config_path()
            self._gguf_cache = resolve_gguf_paths(config_path) if config_path else {}
        return self._gguf_cache

    def _warm_page_cache_for(self, model_id: str) -> None:
        """Warm a model's GGUF into the page cache (no VRAM). Failures swallowed.

        Resolves the model's GGUF path from the llama-swap config; models with
        no GGUF (Ollama proxies, SGLang container lanes) are skipped — the
        real load will warm whatever backing store they use on demand.
        """

        path = self._gguf_paths().get(model_id)
        if not path:
            log.debug("model_pool_warm_skip_no_gguf", model=model_id)
            return
        self._warm_page_cache(model_id, path)

    def _warm_page_cache(self, model_id: str, path: str) -> None:
        """posix_fadvise WILLNEED + chunked read-through of a GGUF. Never raises.

        The read-through is what actually guarantees residency — ``fadvise``
        WILLNEED is advisory readahead the kernel may drop under pressure. The
        chunk buffer is discarded each iteration so only the page cache grows,
        not this process's RSS.
        """

        try:
            with open(path, "rb", buffering=0) as f:
                fd = f.fileno()
                if hasattr(os, "posix_fadvise"):
                    # WILLNEED over the whole file kicks off async readahead.
                    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_WILLNEED)
                read = 0
                while True:
                    chunk = f.read(_PAGECACHE_CHUNK_BYTES)
                    if not chunk:
                        break
                    read += len(chunk)
            log.debug("model_pool_pagecache_warm_ok", model=model_id, path=path, bytes=read)
        except Exception as exc:
            log.warning(
                "model_pool_pagecache_warm_failed",
                model=model_id,
                path=path,
                error=str(exc),
                error_type=type(exc).__name__,
            )

    def _unload_one(self, model_id: str) -> None:
        """POST /api/models/unload/<model_id>. Failures are swallowed."""

        try:
            with httpx.Client(timeout=_UNLOAD_TIMEOUT_S) as client:
                resp = client.post(f"{self._url}/api/models/unload/{model_id}")
                # 200 = ok; 404 means swap doesn't know the model, also fine
                # for our purposes (caller probably misnamed, but we don't
                # gate inference on this).
                if resp.status_code not in (200, 404):
                    resp.raise_for_status()
            log.debug("model_pool_unload_ok", model=model_id, status=resp.status_code)
        except Exception as exc:
            log.warning(
                "model_pool_unload_failed",
                model=model_id,
                error=str(exc),
                error_type=type(exc).__name__,
            )

    def _warm_one(self, model_id: str) -> None:
        """Fire a max_tokens=1 request to coax the model into VRAM. Failures swallowed.

        Distinct from pre-flight in that we do NOT unload after — the
        whole point is to leave the model loaded so the next step's
        first call doesn't pay the cold-load tax.
        """

        try:
            with httpx.Client(timeout=_PREDICTIVE_TIMEOUT_S) as client:
                resp = client.post(
                    f"{self._url}/v1/chat/completions",
                    json=_preflight_body(model_id),
                )
                resp.raise_for_status()
            log.debug("model_pool_warm_ok", model=model_id)
        except Exception as exc:
            log.warning(
                "model_pool_warm_failed",
                model=model_id,
                error=str(exc),
                error_type=type(exc).__name__,
            )


# --------------------------------------------------------------------------
# Convenience helpers for callers (sweep runner, agent solver)
# --------------------------------------------------------------------------


def plan_for_cell(
    *,
    pipeline_id: str,
    model_id: str,
    tools: list[dict[str, Any]] | None = None,
    embedder_model_id: str | None = "qwen3-embedding",
    reranker_model_id: str | None = "qwen3-reranker-0.6b",
) -> PipelineModelPlan:
    """Build a one-step plan from a sweep cell's (model, tools) tuple.

    Today every cell is one step; the embedder + reranker join the step
    iff the cell can fire ``kb_query``. The default model_ids here match
    the lab.models registry; pass ``None`` to omit a side model.
    """

    models: list[str] = [model_id]
    uses_kb = bool(tools) and any(
        isinstance(t, dict) and t.get("name") == "kb_query" for t in (tools or [])
    )
    if uses_kb:
        if embedder_model_id:
            models.append(embedder_model_id)
        if reranker_model_id:
            models.append(reranker_model_id)

    return PipelineModelPlan(
        pipeline_id=pipeline_id,
        steps=[PipelineStep(name="cell", models=models)],
    )
