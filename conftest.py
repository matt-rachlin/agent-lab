"""Repo-root pytest conftest.

ADR-039 runtime enforcement: `run_agent` refuses a tool surface unless it runs
inside the approved container (marker `LAB_AGENT_CONTAINERIZED=1`). Unit and
integration tests exercise `run_agent` with mock tools in a trusted context, so
mark the whole test session as containerized. The dedicated compliance test
(`tests/integration/security/test_adr039_containerization.py`) explicitly clears
this via monkeypatch to verify the refusal path still fires.

Offline enforcement: when ``LAB_OFFLINE_TESTS`` is set (CI's `pytest unit` step
and `just test`), disable all network sockets so the unit suite's offline-ness
is a *checked* property, not an accident of mocking discipline. Unix-domain
sockets stay allowed (some libs use them locally); INET is blocked. Integration
runs (`just test-integration`) never set the flag, so their live
Postgres/Valkey/MinIO/Ollama connections are untouched. A test that genuinely
needs a socket can opt back in with ``@pytest.mark.enable_socket``.
"""

import os

os.environ.setdefault("LAB_AGENT_CONTAINERIZED", "1")
# Same pattern for the diffusion memory-cap guard (lab.diffusion.launch,
# 2026-07-15): unit tests exercise worker main() without a capped cgroup.
os.environ.setdefault("LAB_DIFFUSION_ALLOW_UNCAPPED", "1")

# tiktoken (lab.rag.chunker) caches its BPE ranks in
# ``$TMPDIR/data-gym-cache`` by default — i.e. /tmp, which the box wipes on
# every reboot. The next offline run then tries to re-download cl100k_base and
# pytest-socket blocks it: 96 collection errors across the RAG suite, purely
# because the machine restarted (seen 2026-07-15, first boot after the labjobs
# work). Pin the cache somewhere durable so the offline suite is reboot-proof;
# warm it with `TIKTOKEN_CACHE_DIR=~/.cache/tiktoken python -c "import tiktoken;
# tiktoken.get_encoding('cl100k_base')"` (once, online) if it is ever cold.
os.environ.setdefault("TIKTOKEN_CACHE_DIR", os.path.expanduser("~/.cache/tiktoken"))

# Under the offline socket kill-switch, HuggingFace libraries (imported
# transitively by lab.rag.chunker → embedder → sentence-transformers) do a
# network/DNS check at import time (hub reachability / telemetry / model
# existence), which raises pytest_socket.SocketBlockedError at *collection* on a
# fresh CI runner (locally the check is short-circuited by a warm cache). Force
# fully-offline HF so those imports never touch the network. Set at module import
# — before any test module (hence any HF import) is collected. Only under
# LAB_OFFLINE_TESTS so integration runs can still fetch. (audit N-9 follow-up.)
if os.environ.get("LAB_OFFLINE_TESTS"):
    for _hf_offline_var in (
        "HF_HUB_OFFLINE",
        "TRANSFORMERS_OFFLINE",
        "HF_DATASETS_OFFLINE",
        "HF_HUB_DISABLE_TELEMETRY",
        "HF_HUB_DISABLE_IMPLICIT_TOKEN",
    ):
        os.environ.setdefault(_hf_offline_var, "1")
    # The real offline-collection failure: lab.observability.tracing sets up an
    # OTLP gRPC exporter at http://localhost:4317, whose creation does a
    # socket.getaddrinfo that pytest-socket blocks on a runner with no collector
    # (locally Tempo is up so it silently succeeds). tracing.setup_tracing()
    # already skips the exporter when the endpoint is the literal "none" —
    # so pin it, plus the standard OTEL kill-switch. (audit N-9 follow-up 2.)
    os.environ.setdefault("LAB_OTEL_EXPORTER_URL", "none")


def pytest_configure(config: object) -> None:
    """Arm pytest-socket's network kill-switch under LAB_OFFLINE_TESTS."""
    if os.environ.get("LAB_OFFLINE_TESTS"):
        from pytest_socket import disable_socket

        # allow_unix_socket=True: unix-domain sockets (e.g. some local IPC) are
        # not network egress; only INET/INET6 connections are blocked.
        disable_socket(allow_unix_socket=True)
