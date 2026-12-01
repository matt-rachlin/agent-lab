"""lab.diffusion.backends.comfyui_api — client + hardening (CPU-only).

Exercises the ComfyUI client against a **fake local HTTP server** (a real threaded
http.server standing in for the sandboxed ComfyUI) with a fake container manager
and stubbed GPU guards — no podman, no GPU, no ComfyUI. Also pins the workflow
templating and the podman-argv containment invariants.
"""

from __future__ import annotations

import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

import pytest
from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.backends import comfyui_api
from lab.diffusion.backends.comfyui_api import (
    ComfyUIBackend,
    build_comfy_podman_cmd,
    render_sdxl_workflow,
)
from lab.diffusion.registry import Registry
from lab.diffusion.request import GenerationRequest, JobState

# A minimal but valid 1x1 PNG.
_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000d4944415478da6360000002000154a24f1a0000000049454e44ae426082"
)


class _FakeComfyHandler(BaseHTTPRequestHandler):
    prompt_id = "p1"

    def log_message(self, *_a: Any) -> None:  # silence
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/system_stats":
            self._send(200, json.dumps({"system": {}}).encode())
        elif path.startswith("/history/"):
            hist = {
                self.prompt_id: {
                    "outputs": {
                        "9": {
                            "images": [{"filename": "img.png", "subfolder": "", "type": "output"}]
                        }
                    }
                }
            }
            self._send(200, json.dumps(hist).encode())
        elif path == "/view":
            self._send(200, _PNG, ctype="image/png")
        else:
            self._send(404, b"{}")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if urlparse(self.path).path == "/prompt":
            self._send(200, json.dumps({"prompt_id": self.prompt_id}).encode())
        else:
            self._send(404, b"{}")


@pytest.fixture
def fake_comfy_server() -> Any:
    server = HTTPServer(("127.0.0.1", 0), _FakeComfyHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


class _FakeContainer:
    def __init__(self, base_url: str) -> None:
        self._base = base_url
        self.started = False
        self.stopped = False

    @property
    def base_url(self) -> str:
        return self._base

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True


class _FakeRegistry:
    def get(self, model_id: str) -> Any:
        # comfy_ckpt is a diffusers folder name under the comfyui-diffusers farm
        # (the HF cache has no single-file checkpoint), not a .safetensors file.
        return type("E", (), {"id": model_id, "comfy_ckpt": "sdxl-base"})()


# --------------------------------------------------------------------------- #
# Workflow templating
# --------------------------------------------------------------------------- #
def test_render_sdxl_workflow_patches_request_params() -> None:
    req = GenerationRequest(
        prompt="a red cube", negative_prompt="blurry", width=768, height=512, steps=12
    )
    graph = render_sdxl_workflow(req, ckpt_name="sdxl-base", seed=42)
    assert "_comment" not in graph
    # Node 4 is DiffusersLoader (the HF cache has no single-file checkpoint), so the
    # request's model resolves to a diffusers folder name, not a .safetensors file.
    assert graph["4"]["class_type"] == "DiffusersLoader"
    assert graph["4"]["inputs"]["model_path"] == "sdxl-base"
    assert graph["6"]["inputs"]["text"] == "a red cube"
    assert graph["7"]["inputs"]["text"] == "blurry"
    assert graph["5"]["inputs"]["width"] == 768
    assert graph["5"]["inputs"]["height"] == 512
    assert graph["3"]["inputs"]["seed"] == 42
    assert graph["3"]["inputs"]["steps"] == 12


# --------------------------------------------------------------------------- #
# Containment invariants (ADR-073 Invariant / ADR-076)
# --------------------------------------------------------------------------- #
def test_podman_cmd_encodes_the_sandbox_invariants() -> None:
    argv = build_comfy_podman_cmd(name="c1", models_dir="/home/user/.cache/huggingface-diffusion")
    joined = " ".join(argv)
    # CDI GPU, runc (not gVisor), internal egress-denied net, ro model store,
    # localhost-only publish, no-new-privileges.
    assert "--runtime runc" in joined
    assert "--device nvidia.com/gpu=0" in joined
    assert "--network lab-comfyui-internal" in joined
    assert "ro=true" in joined
    assert "127.0.0.1:8188:8188" in joined
    assert "no-new-privileges" in joined
    # SELinux-enforcing box: CDI /dev/nvidia* nodes need label=disable (lab-standard
    # GPU-container setting) or NVML fails with "Insufficient Permissions".
    assert "label=disable" in joined
    # keep-id: reads the mode-0750 ro cache as owner without chmod'ing the host.
    assert "--userns keep-id:uid=10001,gid=10001" in joined
    # The writable base dir stays container-local — never --base-directory /models
    # (that would demand writable dirs inside the read-only model store).
    assert "--base-directory" not in joined
    # Never publishes on a public IP (host bind is 127.0.0.1-only). The server
    # LISTENS on 0.0.0.0 inside the container (pasta forwards the published port to
    # a non-loopback interface), which is not off-box exposure.
    assert "--publish 127.0.0.1:8188:8188" in joined
    assert "0.0.0.0:" not in joined  # no 0.0.0.0-bound publish
    assert "--listen 0.0.0.0" in joined
    assert "manager" not in joined.lower()
    assert argv[0] == "podman"


# --------------------------------------------------------------------------- #
# End-to-end client against the fake server
# --------------------------------------------------------------------------- #
def test_backend_runs_full_job_lifecycle(
    fake_comfy_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Stub the GPU guards: a no-op lease + always-free probe.
    @contextlib.contextmanager
    def _fake_lease(**_kw: Any) -> Any:
        yield

    monkeypatch.setattr(comfyui_api, "_gpu_guards", lambda: (_fake_lease, lambda **_kw: True))

    container = _FakeContainer(fake_comfy_server)
    backend = ComfyUIBackend(
        registry=cast(Registry, _FakeRegistry()),
        store=ArtifactStore(root=tmp_path),
        container_factory=lambda: container,
        poll_interval_sec=0.01,
    )
    req = GenerationRequest(prompt="a red cube", model_id="sdxl-base", seeds=[7])

    handle = backend.submit(req)
    assert handle.status is JobState.SUCCEEDED
    result = backend.fetch(handle)
    assert result.backend == "comfyui"
    assert len(result.artifact_shas) == 1
    # The output PNG landed content-addressed in the store.
    sha = result.artifact_shas[0]
    stored = ArtifactStore(root=tmp_path).path_for(sha, "image", ".png")
    assert stored.exists()
    assert stored.read_bytes() == _PNG
    # Per-job lifecycle: the container was started AND torn down.
    assert container.started
    assert container.stopped


def test_backend_marks_failure_and_tears_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    @contextlib.contextmanager
    def _fake_lease(**_kw: Any) -> Any:
        yield

    monkeypatch.setattr(comfyui_api, "_gpu_guards", lambda: (_fake_lease, lambda **_kw: True))

    # A container whose base_url points nowhere -> health check times out fast.
    container = _FakeContainer("http://127.0.0.1:1")
    backend = ComfyUIBackend(
        registry=cast(Registry, _FakeRegistry()),
        store=ArtifactStore(root=tmp_path),
        container_factory=lambda: container,
        poll_interval_sec=0.01,
    )
    # Shrink the health timeout via monkeypatching the method's default is awkward;
    # instead the unreachable port raises URLError immediately each poll, and the
    # health loop exits after its window — force a tiny window by patching time.
    monkeypatch.setattr(
        backend, "_wait_health", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("unhealthy"))
    )
    handle = backend.submit(GenerationRequest(prompt="x", model_id="sdxl-base"))
    assert handle.status is JobState.FAILED
    assert container.stopped  # torn down even on failure
