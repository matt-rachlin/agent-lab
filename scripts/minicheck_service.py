"""MiniCheck verification sidecar.

Tiny synchronous FastAPI service exposing MiniCheck-Flan-T5-Large so runsc
containers can verify claims against passages over the host tailnet, the same
way they reach ollama / MLflow. The model is loaded once at startup.

Run:
    /data/lab/code/.venv-interp/bin/python -m uvicorn \
        --app-dir /data/lab/code/scripts minicheck_service:app \
        --host 0.0.0.0 --port 8765
"""

from __future__ import annotations

import os
from typing import Any, Literal

import httpx
from fastapi import FastAPI, Response
from minicheck.minicheck import MiniCheck
from pydantic import BaseModel, Field

MODEL_NAME = "flan-t5-large"
CACHE_DIR = "/data/lab/models/minicheck"
# Default 0.5 is the measured calibration FP<5% operating point
# (analysis/exp-053d/minicheck-ft5-calibration.json: tau=0.5 -> fp_rate=0.0278).
TAU = float(os.environ.get("MINICHECK_TAU", "0.5"))

# Bespoke-MiniCheck-7B backend (LLM-AggreFact leader, balanced acc 77.4;
# docs/research/claim-verifier-selection-2026-07-10.md). Served locally by
# ollama (generative yes/no), addressed by request-time keep_alive so it does
# not evict the lab's other loaded models permanently. Threshold-free: the
# verdict is the yes/no token, so ``max_prob`` is 1.0/0.0 and ``tau`` is null.
_OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434") + "/api/generate"
_BESPOKE_MODEL = os.environ.get("BESPOKE_MINICHECK_MODEL", "bespoke-minicheck")

app = FastAPI(title="minicheck-sidecar")

# Loaded once at import/startup, reused for every request.
_scorer = MiniCheck(model_name=MODEL_NAME, cache_dir=CACHE_DIR)


class CheckRequest(BaseModel):
    claim: str
    passages: list[str] = Field(default_factory=list)
    backend: Literal["ft5", "bespoke"] = "ft5"


class CheckResponse(BaseModel):
    max_prob: float
    probs: list[float] = Field(default_factory=list)
    supported: bool
    tau: float | None
    backend: str = "ft5"


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "ok": True,
        "backends": {
            "ft5": {"model": MODEL_NAME, "tau": TAU},
            "bespoke": {"model": _BESPOKE_MODEL, "ollama": _OLLAMA_URL, "tau": None},
        },
        # Legacy top-level fields (ft5) retained for existing callers.
        "model": MODEL_NAME,
        "tau": TAU,
    }


def _bespoke_supported(claim: str, doc: str) -> bool:
    """One Bespoke-MiniCheck-7B judgement of (doc, claim) via the local ollama
    (60 s timeout). Returns True iff the model's first token is ``yes``."""

    payload: dict[str, Any] = {
        "model": _BESPOKE_MODEL,
        "prompt": f"Document: {doc}\n\nClaim: {claim}",
        "stream": False,
        "keep_alive": "10m",
        "options": {"num_predict": 4, "temperature": 0, "num_ctx": 4096},
    }
    resp = httpx.post(_OLLAMA_URL, json=payload, timeout=60.0)
    resp.raise_for_status()
    text = str(resp.json().get("response", "")).strip().lower()
    return text.startswith("yes")


@app.post("/check", response_model=CheckResponse)
def check(req: CheckRequest, response: Response) -> CheckResponse:
    if not req.passages:
        tau = None if req.backend == "bespoke" else TAU
        return CheckResponse(max_prob=0.0, probs=[], supported=False, tau=tau, backend=req.backend)

    if req.backend == "bespoke":
        # Per-passage generative check; short-circuit on the first support.
        try:
            for passage in req.passages:
                if _bespoke_supported(req.claim, passage):
                    return CheckResponse(
                        max_prob=1.0, probs=[], supported=True, tau=None, backend="bespoke"
                    )
        except (httpx.HTTPError, ValueError, OSError):
            # The body soft-degrades on a non-2xx; surface a 502 so it does.
            response.status_code = 502
            return CheckResponse(
                max_prob=0.0, probs=[], supported=False, tau=None, backend="bespoke"
            )
        return CheckResponse(max_prob=0.0, probs=[], supported=False, tau=None, backend="bespoke")

    # ft5 (default): one batched scorer.score call: docs=[p1..pn], claims=[claim]*n.
    _pred, max_support_prob, _chunks, _per_chunk = _scorer.score(
        docs=list(req.passages),
        claims=[req.claim] * len(req.passages),
    )

    probs = [float(p) for p in max_support_prob]
    max_prob = max(probs) if probs else 0.0
    return CheckResponse(
        max_prob=max_prob,
        probs=probs,
        supported=max_prob >= TAU,
        tau=TAU,
        backend="ft5",
    )
