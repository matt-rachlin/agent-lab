"""media_generator tool surface + out-of-process execution backends (Phase 4).

The tools an LLM drives (``generate_image``, ``edit_image``, ``critique_image``,
``score_image``, ``upscale``, ``cutout``, ``refine``) are thin wrappers over an
injected :class:`MediaBackend`. **The body process never loads a model** (plan
§2.2): every GPU op runs out-of-process, and the critic is a remote VLM over the
lab LiteLLM proxy — no torch is ever imported in this module.

Two backends ship:

* :class:`WorkerSubprocessBackend` (DEFAULT) — the GPU-host path. Spawns
  ``lab.diffusion.media_worker`` in ``.venv-diffusion`` per op (process-per-job,
  ADR-076 rule 4); critique + refine run torch-less here (LiteLLM VLM + a
  subprocess generator). This is the working default and what the mocked tests
  exercise.
* :class:`UdsServiceBackend` — the CONTAINER path (plan §2.2 decision: "the
  container gets the UDS/HTTP tool surface, not the GPU"). Submits requests to the
  host ``lab.diffusion.service`` over the mounted AF_UNIX socket; the GPU + lease
  stay on the host. Selected by ``LAB_MEDIA_BACKEND=uds`` (set in
  ``conf/agents/diffusion-tools.yaml``). ``generate`` / ``refine`` / ``critique``
  work over UDS today; ``edit`` / ``upscale`` / ``cutout`` / ``score`` raise
  :class:`HostRouteUnavailable` until the host service grows those routes (the
  deferred host-service expansion flagged in ADR-076 Neutral/TBD) — an honest,
  visible gap, never a silent no-op.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Protocol

from lab.platform.agent_runtime import Tool

__all__ = [
    "MEDIA_GENERATOR_ACTOR",
    "HostRouteUnavailable",
    "MediaBackend",
    "MediaToolError",
    "UdsServiceBackend",
    "WorkerSubprocessBackend",
    "build_tools",
    "select_backend",
]

#: Actor identity the body runs under (authz + audit key).
MEDIA_GENERATOR_ACTOR = "media_generator"

#: The torch-carrying runtime venv the media worker runs in (ADR-073 §2).
_DIFFUSION_VENV = Path(os.environ.get("LAB_DIFFUSION_VENV", "/data/lab/code/.venv-diffusion"))

#: Default critic model on the lab LiteLLM proxy (Qwen2.5-VL; ``-local`` alias).
DEFAULT_CRITIC_MODEL = "qwen2.5-vl-7b-local"

#: Default image model when the caller/LLM pins none.
#:
#: The body MUST default this rather than leave ``model_id=None`` to the backend
#: router: ``DiffusersLocalBackend._resolve_entry`` falls back to
#: ``agent_selectable(intent)[0]`` **without filtering on request.modality**, and
#: that pool is alphabetical — so an unpinned *image* request resolves to
#: ``ace-step-v1.5-xl-turbo``, an **audio** model (verified 2026-07-15). Until the
#: router filters by modality (reported; owner: lab.diffusion.backends), pinning a
#: fast cached image model here is what keeps generate_image honest.
#: Sana-Sprint 1.6B: ~12 s at 512², weights already in the diffusion HF cache.
DEFAULT_IMAGE_MODEL = "sana-sprint-1.6b"

#: A 64-hex sha256 content address (vs a filesystem path).
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")

_RESULT_PREFIX = "RESULT:"


class MediaToolError(RuntimeError):
    """A media tool failed (worker crash, unparseable result, missing venv)."""


class HostRouteUnavailable(MediaToolError):
    """The containerized UDS backend has no host-service route for this op yet."""


# --------------------------------------------------------------------------- #
# Backend protocol
# --------------------------------------------------------------------------- #
class MediaBackend(Protocol):
    """Executes the media ops out-of-process (the body never loads a model)."""

    def generate(self, **kw: Any) -> dict[str, Any]: ...
    def edit(self, **kw: Any) -> dict[str, Any]: ...
    def upscale(self, **kw: Any) -> dict[str, Any]: ...
    def cutout(self, **kw: Any) -> dict[str, Any]: ...
    def score(self, **kw: Any) -> dict[str, Any]: ...
    def critique(self, **kw: Any) -> dict[str, Any]: ...
    def refine(self, **kw: Any) -> dict[str, Any]: ...


def _resolve_image(image: str) -> str:
    """Resolve a tool ``image`` arg (a sha256 content-address or a path) to a path."""
    if _SHA_RE.match(image):
        from lab.diffusion.artifacts import ArtifactStore

        return str(ArtifactStore().path_for(image, "image", "png"))
    return image


# --------------------------------------------------------------------------- #
# Default backend — .venv-diffusion subprocess (process-per-job)
# --------------------------------------------------------------------------- #
class WorkerSubprocessBackend:
    """Runs GPU ops via ``lab.diffusion.media_worker`` in ``.venv-diffusion``.

    critique + refine run torch-less *here* (LiteLLM VLM + a subprocess generator)
    — they need no GPU in this process.
    """

    def __init__(
        self,
        *,
        venv_python: Path | None = None,
        gpu_wait_sec: float = 600.0,
        critic_model: str = DEFAULT_CRITIC_MODEL,
    ) -> None:
        self._python = venv_python or (_DIFFUSION_VENV / "bin" / "python")
        self._gpu_wait_sec = gpu_wait_sec
        self._critic_model = critic_model

    # ── subprocess plumbing ──────────────────────────────────────────────────
    def _worker_env(self) -> dict[str, str]:
        """Env for the worker: lab.* on PYTHONPATH from THIS checkout (worktree-safe)."""
        env = dict(os.environ)
        # .../packages/lab-bodies/src/lab/bodies/media_generator/tools.py
        packages_root = Path(__file__).resolve().parents[5]
        src_dirs = [str(p) for p in sorted(packages_root.glob("*/src")) if p.is_dir()]
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            os.pathsep.join([*src_dirs, existing]) if existing else os.pathsep.join(src_dirs)
        )
        return env

    def _run_worker(self, op: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._python.exists():
            raise MediaToolError(
                f".venv-diffusion python not found at {self._python} — run "
                "scripts/diffusion_venv_bootstrap.sh first."
            )
        cmd = [
            str(self._python),
            "-m",
            "lab.diffusion.media_worker",
            "--op",
            op,
            "--payload-json",
            json.dumps(payload),
        ]
        proc = subprocess.run(
            cmd, capture_output=True, text=True, env=self._worker_env(), check=False
        )
        result = _parse_worker_result(proc.stdout)
        if result is None:
            tail = (proc.stderr or "").strip()[-800:]
            raise MediaToolError(
                f"media worker '{op}' produced no result (exit {proc.returncode}): {tail}"
            )
        if "error" in result and "status" not in result:
            raise MediaToolError(f"media worker '{op}' failed: {result['error']}")
        return result

    def _generation_request(self, **kw: Any) -> dict[str, Any]:
        """Build a validated GenerationRequest JSON payload (lazy lab.diffusion import)."""
        from lab.diffusion.request import GenerationRequest, Intent, Modality

        req = GenerationRequest(
            modality=Modality.IMAGE,
            prompt=kw["prompt"],
            negative_prompt=kw.get("negative"),
            seeds=list(kw.get("seeds") or []),
            steps=kw.get("steps"),
            width=kw.get("width"),
            height=kw.get("height"),
            model_id=kw.get("model_id") or DEFAULT_IMAGE_MODEL,
            intent=Intent(kw.get("intent", "internal")),
            control_signals=kw.get("control_signals") or [],
            refs=kw.get("refs") or [],
        )
        return req.model_dump(mode="json")

    # ── ops ──────────────────────────────────────────────────────────────────
    def generate(self, **kw: Any) -> dict[str, Any]:
        payload = {"request": self._generation_request(**kw), "gpu_wait_sec": self._gpu_wait_sec}
        return self._run_worker("generate", payload)

    def edit(self, **kw: Any) -> dict[str, Any]:
        # Differential-diffusion inpaint: an `inpaint` control signal marks the
        # region to repaint (controlled_t2i recipe; no new pipeline file).
        control = [
            {"kind": "inpaint", "path": _resolve_image(kw["mask"]), "weight": kw.get("weight", 1.0)}
        ]
        request = self._generation_request(
            prompt=kw["prompt"],
            negative=kw.get("negative"),
            model_id=kw.get("model_id"),
            width=kw.get("width"),
            height=kw.get("height"),
            control_signals=control,
            refs=[_resolve_image(kw["image"])],
        )
        return self._run_worker("edit", {"request": request, "gpu_wait_sec": self._gpu_wait_sec})

    def upscale(self, **kw: Any) -> dict[str, Any]:
        return self._run_worker(
            "upscale", {"src": _resolve_image(kw["image"]), "scale": kw.get("scale", 4)}
        )

    def cutout(self, **kw: Any) -> dict[str, Any]:
        return self._run_worker("cutout", {"src": _resolve_image(kw["image"])})

    def score(self, **kw: Any) -> dict[str, Any]:
        return self._run_worker(
            "score",
            {
                "src": _resolve_image(kw["image"]),
                "prompt": kw.get("prompt", ""),
                "metric": kw.get("metric", "pickscore"),
            },
        )

    def critique(self, **kw: Any) -> dict[str, Any]:
        return _critique_via_litellm(
            image_path=_resolve_image(kw["image"]),
            prompt=kw["prompt"],
            model=self._critic_model,
        )

    def refine(self, **kw: Any) -> dict[str, Any]:
        return _refine_loop(
            prompt=kw["prompt"],
            generate=lambda p, seed: self._refine_generate(p, seed, kw.get("model_id")),
            critic_model=self._critic_model,
            budget=int(kw.get("budget", 3)),
            threshold=float(kw.get("threshold", 0.8)),
        )

    def _refine_generate(self, prompt: str, seed: int | None, model_id: str | None) -> Any:
        from lab.diffusion.refine import GeneratedImage

        seeds = [seed] if seed is not None else []
        res = self.generate(prompt=prompt, seeds=seeds, model_id=model_id)
        shas = res.get("artifact_shas") or []
        if not shas:
            raise MediaToolError("refine: generate produced no artifact")
        sha = shas[0]
        return GeneratedImage(sha=sha, image_path=Path(_resolve_image(sha)), seed=seed)


# --------------------------------------------------------------------------- #
# Container backend — UDS client to the host generation service
# --------------------------------------------------------------------------- #
class UdsServiceBackend:
    """Container-path backend: submits to the host UDS generation service.

    The GPU + lease stay on the host (plan §2.2). ``generate`` submits/poll/fetch
    over the mounted AF_UNIX socket; ``critique`` is a remote VLM; ``refine`` loops
    those two client-side. The host UDS service exposes only generation today, so
    ``edit``/``upscale``/``cutout``/``score`` raise :class:`HostRouteUnavailable`
    (deferred host-service expansion — surfaced, never silent).
    """

    def __init__(
        self,
        *,
        socket_path: str | None = None,
        poll_interval_sec: float = 1.0,
        timeout_sec: float = 900.0,
        critic_model: str = DEFAULT_CRITIC_MODEL,
    ) -> None:
        self._socket = socket_path or os.environ.get(
            "LAB_DIFFUSION_SOCKET", "/run/lab-diffusion.sock"
        )
        self._poll = poll_interval_sec
        self._timeout = timeout_sec
        self._critic_model = critic_model

    def generate(self, **kw: Any) -> dict[str, Any]:
        from lab.diffusion.request import GenerationRequest, Intent, Modality

        req = GenerationRequest(
            modality=Modality.IMAGE,
            prompt=kw["prompt"],
            negative_prompt=kw.get("negative"),
            seeds=list(kw.get("seeds") or []),
            steps=kw.get("steps"),
            width=kw.get("width"),
            height=kw.get("height"),
            model_id=kw.get("model_id") or DEFAULT_IMAGE_MODEL,
            intent=Intent(kw.get("intent", "internal")),
        )
        handle = _uds_json(self._socket, "POST", "/submit", req.model_dump_json())
        job_id = handle.get("job_id")
        if not job_id:
            raise MediaToolError(f"host service returned no job_id: {handle!r}")
        import time

        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            polled = _uds_json(self._socket, "GET", f"/poll?job_id={job_id}", None)
            if polled.get("status") in ("succeeded", "failed"):
                break
            time.sleep(self._poll)
        return _uds_json(self._socket, "GET", f"/fetch?job_id={job_id}", None)

    def edit(self, **kw: Any) -> dict[str, Any]:
        raise HostRouteUnavailable("edit over UDS needs a host-service /edit route (deferred)")

    def upscale(self, **kw: Any) -> dict[str, Any]:
        raise HostRouteUnavailable(
            "upscale over UDS needs a host-service /upscale route (deferred)"
        )

    def cutout(self, **kw: Any) -> dict[str, Any]:
        raise HostRouteUnavailable("cutout over UDS needs a host-service /cutout route (deferred)")

    def score(self, **kw: Any) -> dict[str, Any]:
        raise HostRouteUnavailable("score over UDS needs a host-service /score route (deferred)")

    def _pixels(self, image: str) -> bytes:
        """Fetch an artifact's bytes for the critic over the generation socket.

        In the container the host artifact store is NOT mounted — it cannot be:
        0750 dirs / 0640 files owned by uid 1000 vs this process's uid 10001, and
        ``ArtifactStore.store_bytes`` writes under the host umask, so images
        generated *mid-loop* would be born unreadable even after a one-time chmod.
        A sha is therefore read over the same UDS the generation calls use; a plain
        path (host/test use) is read from disk.
        """
        if _SHA_RE.match(image):
            return _uds_bytes(self._socket, f"/artifact?sha={image}&modality=image&ext=png")
        return Path(image).read_bytes()

    def critique(self, **kw: Any) -> dict[str, Any]:
        return _critique_via_litellm(
            image_bytes=self._pixels(kw["image"]),
            prompt=kw["prompt"],
            model=self._critic_model,
        )

    def refine(self, **kw: Any) -> dict[str, Any]:
        return _refine_loop(
            prompt=kw["prompt"],
            generate=lambda p, seed: self._refine_generate(p, seed, kw.get("model_id")),
            critic_model=self._critic_model,
            budget=int(kw.get("budget", 3)),
            threshold=float(kw.get("threshold", 0.8)),
        )

    def _refine_generate(self, prompt: str, seed: int | None, model_id: str | None) -> Any:
        from lab.diffusion.refine import GeneratedImage

        res = self.generate(
            prompt=prompt, seeds=[seed] if seed is not None else [], model_id=model_id
        )
        shas = res.get("artifact_shas") or []
        if not shas:
            raise MediaToolError("refine: generate produced no artifact")
        # image_bytes, not image_path: the store is unmounted in the container
        # (see _pixels), so the loop carries the pixels it fetched over the UDS.
        return GeneratedImage(sha=shas[0], image_bytes=self._pixels(shas[0]), seed=seed)


# --------------------------------------------------------------------------- #
# Shared torch-less helpers (critique + refine)
# --------------------------------------------------------------------------- #
def _critique_via_litellm(
    *,
    prompt: str,
    model: str,
    image_path: str | None = None,
    image_bytes: bytes | None = None,
) -> dict[str, Any]:
    """Structured VLM critique of an image against a prompt (LiteLLM; no GPU here).

    Takes the image as a readable ``image_path`` (host backend) or as raw
    ``image_bytes`` (container backend — the store is unmounted there, so the
    pixels arrive over the UDS; see :meth:`UdsServiceBackend._pixels`).
    """
    from lab.diffusion.refine import GeneratedImage, LitellmVLMCritic

    if (image_path is None) == (image_bytes is None):
        raise MediaToolError("critique needs exactly one of image_path / image_bytes")
    subject = (
        GeneratedImage(sha="", image_bytes=image_bytes)
        if image_bytes is not None
        else GeneratedImage(sha="", image_path=Path(str(image_path)))
    )
    critic = LitellmVLMCritic(model=model)
    critique = critic.critique(subject, prompt)
    return {
        "score": critique.score,
        "all_passed": critique.all_passed,
        "elements": [
            {"element": e.element, "passed": e.passed, "note": e.note} for e in critique.elements
        ],
        "revised_prompt": critique.revised_prompt,
    }


def _refine_loop(
    *,
    prompt: str,
    generate: Any,
    critic_model: str,
    budget: int,
    threshold: float,
) -> dict[str, Any]:
    """Run the generate→critique→regenerate loop and summarize it (torch-less)."""
    from lab.diffusion.refine import LitellmVLMCritic, refine

    result = refine(
        prompt,
        generate,
        critic=LitellmVLMCritic(model=critic_model),
        budget=budget,
        score_threshold=threshold,
    )
    best = result.best
    return {
        "best_sha": best.image.sha,
        "best_score": best.gate_score,
        "iterations": result.iterations,
        "stop_reason": result.stop_reason.value,
        "scores": [round(s.gate_score, 4) for s in result.steps],
    }


def _parse_worker_result(stdout: str) -> dict[str, Any] | None:
    for line in reversed(stdout.splitlines()):
        if line.startswith(_RESULT_PREFIX):
            try:
                parsed: dict[str, Any] = json.loads(line[len(_RESULT_PREFIX) :])
            except json.JSONDecodeError:
                return None
            return parsed
    return None


# --------------------------------------------------------------------------- #
# AF_UNIX HTTP client (stdlib http.client over a unix socket)
# --------------------------------------------------------------------------- #
def _uds_request(socket_path: str, method: str, path: str, body: str | None) -> tuple[int, bytes]:
    """One HTTP request to the host generation service over its AF_UNIX socket."""
    import http.client
    import socket

    class _UnixConn(http.client.HTTPConnection):
        def connect(self) -> None:
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(self.timeout)
            self.sock.connect(socket_path)

    conn = _UnixConn("localhost", timeout=60)
    try:
        headers = {"Content-Type": "application/json"} if body is not None else {}
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def _uds_json(socket_path: str, method: str, path: str, body: str | None) -> dict[str, Any]:
    """One JSON round-trip to the host generation service."""
    _status, raw = _uds_request(socket_path, method, path, body)
    try:
        data: dict[str, Any] = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MediaToolError(f"host service returned non-JSON: {raw[:200]!r}") from exc
    return data


def _uds_bytes(socket_path: str, path: str) -> bytes:
    """Fetch raw bytes (an artifact) from the host generation service."""
    status, raw = _uds_request(socket_path, "GET", path, None)
    if status != 200:
        raise MediaToolError(f"host service GET {path} → {status}: {raw[:200]!r}")
    return raw


def select_backend() -> MediaBackend:
    """Pick the backend from ``LAB_MEDIA_BACKEND`` (``uds`` = container path)."""
    if os.environ.get("LAB_MEDIA_BACKEND", "").lower() == "uds":
        return UdsServiceBackend()
    return WorkerSubprocessBackend()


# --------------------------------------------------------------------------- #
# Tool definitions
# --------------------------------------------------------------------------- #
_IMAGE_REF = "A generated-image reference: either a 64-hex sha256 content-address (as returned by generate_image) or a filesystem path."

_GENERATE_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string", "description": "Text prompt to render."},
        "negative": {"type": "string", "description": "Optional negative prompt."},
        "model_id": {
            "type": "string",
            "description": f"Registry model id. Omit to use the default ({DEFAULT_IMAGE_MODEL}).",
        },
        "seeds": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "Seed(s); one image each.",
        },
        "steps": {"type": "integer", "description": "Inference steps (default: family policy)."},
        "width": {"type": "integer"},
        "height": {"type": "integer"},
    },
    "required": ["prompt"],
}
_EDIT_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "image": {"type": "string", "description": _IMAGE_REF},
        "mask": {"type": "string", "description": "The inpaint region/mask image (sha or path)."},
        "prompt": {"type": "string", "description": "What to render in the masked region."},
        "negative": {"type": "string"},
        "model_id": {"type": "string"},
    },
    "required": ["image", "mask", "prompt"],
}
_CRITIQUE_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "image": {"type": "string", "description": _IMAGE_REF},
        "prompt": {
            "type": "string",
            "description": "The target description to check the image against.",
        },
    },
    "required": ["image", "prompt"],
}
_SCORE_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "image": {"type": "string", "description": _IMAGE_REF},
        "prompt": {"type": "string", "description": "Prompt the image was generated for."},
        "metric": {
            "type": "string",
            "description": "Scorer metric (e.g. pickscore, hpsv2, vqascore).",
        },
    },
    "required": ["image", "prompt"],
}
_UPSCALE_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "image": {"type": "string", "description": _IMAGE_REF},
        "scale": {"type": "integer", "description": "Upscale factor (default 4)."},
    },
    "required": ["image"],
}
_CUTOUT_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {"image": {"type": "string", "description": _IMAGE_REF}},
    "required": ["image"],
}
_REFINE_PARAMS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string", "description": "Target description to iterate toward."},
        "model_id": {"type": "string"},
        "budget": {"type": "integer", "description": "Max generate→critique iterations (2-4)."},
        "threshold": {
            "type": "number",
            "description": "Stop once the gate score reaches this (0-1).",
        },
    },
    "required": ["prompt"],
}


def build_tools(backend: MediaBackend | None = None) -> list[Tool]:
    """The seven media_generator tools, bound to ``backend`` (default: env-selected).

    side_effects: generate/edit/upscale/cutout/refine emit persisted artifacts
    (``write_local``); critique/score are read-only analysis (``read``).
    """
    be = backend or select_backend()
    return [
        Tool(
            name="generate_image",
            description="Generate image(s) from a text prompt via the diffusion backend. Returns artifact sha256(s).",
            parameters=_GENERATE_PARAMS,
            impl=be.generate,
            side_effect="write_local",
            capability="diffusion_generate",
        ),
        Tool(
            name="edit_image",
            description="Differential-diffusion inpaint: repaint the masked region of an image per a prompt. Returns the edited artifact sha256(s).",
            parameters=_EDIT_PARAMS,
            impl=be.edit,
            side_effect="write_local",
            capability="diffusion_edit",
        ),
        Tool(
            name="critique_image",
            description="Ask a vision-language critic whether an image satisfies every element of a target description. Returns a structured per-element critique + score.",
            parameters=_CRITIQUE_PARAMS,
            impl=be.critique,
            side_effect="read",
            capability="vlm_critique",
        ),
        Tool(
            name="score_image",
            description="Score an image against its prompt with a diffusion eval metric (alignment/preference). Returns the metric value.",
            parameters=_SCORE_PARAMS,
            impl=be.score,
            side_effect="read",
            capability="diffusion_score",
        ),
        Tool(
            name="upscale",
            description="Upscale an image via the vision sidecar's super-resolution (Real-ESRGAN/Swin2SR, loader-side tiling); flagged PIL-Lanczos fallback when the sidecar is down. Returns the upscaled artifact sha256.",
            parameters=_UPSCALE_PARAMS,
            impl=be.upscale,
            side_effect="write_local",
            capability="diffusion_upscale",
        ),
        Tool(
            name="cutout",
            description="Remove an image's background to a transparent PNG cutout via the vision sidecar's BiRefNet matting; flagged opaque passthrough when the sidecar is down. Returns the cutout artifact sha256.",
            parameters=_CUTOUT_PARAMS,
            impl=be.cutout,
            side_effect="write_local",
            capability="diffusion_cutout",
        ),
        Tool(
            name="refine",
            description="Run the generate→VLM-critique→regenerate loop toward a target description; returns the best artifact + per-iteration scores.",
            parameters=_REFINE_PARAMS,
            impl=be.refine,
            side_effect="write_local",
            capability="diffusion_refine",
        ),
    ]
