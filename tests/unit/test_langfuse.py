"""Unit tests for ``lab.observability.langfuse``.

The soft-import + RuntimeError-on-init contract is identical to the
Phoenix module's; these tests exercise it without requiring the
``langfuse`` package to be installed.
"""

from __future__ import annotations

import importlib
import sys
from unittest.mock import MagicMock, patch

import pytest

from lab.observability import langfuse as langfuse_mod


@pytest.fixture(autouse=True)
def _reset_langfuse_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts with a clean module-level config flag and no env keys."""
    langfuse_mod._reset_for_tests()
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_HOST", raising=False)
    yield
    langfuse_mod._reset_for_tests()


# ---------------------------------------------------------------------------
# Soft-import contract
# ---------------------------------------------------------------------------


def test_module_imports_without_langfuse_installed() -> None:
    assert "lab.observability.langfuse" in sys.modules
    assert hasattr(langfuse_mod, "init_langfuse")
    assert hasattr(langfuse_mod, "log_trace")
    assert hasattr(langfuse_mod, "is_available")


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


def test_is_available_returns_false_when_langfuse_missing() -> None:
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            raise ImportError("no module named langfuse")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with patch.object(importlib, "import_module", side_effect=fake_import):
        assert langfuse_mod.is_available() is False


def test_is_available_returns_false_without_keys() -> None:
    """No LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY -> False, no ping."""
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            return MagicMock()
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(langfuse_mod, "_ping") as mock_ping,
    ):
        assert langfuse_mod.is_available() is False
    mock_ping.assert_not_called()


def test_is_available_returns_false_when_host_down(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            return MagicMock()
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(langfuse_mod, "_ping", return_value=False),
    ):
        assert langfuse_mod.is_available() is False


# ---------------------------------------------------------------------------
# init_langfuse
# ---------------------------------------------------------------------------


def test_init_langfuse_raises_runtime_error_when_dep_missing() -> None:
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            raise ImportError("no module named langfuse")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        pytest.raises(RuntimeError, match="langfuse is not installed"),
    ):
        langfuse_mod.init_langfuse(
            host="http://localhost:3000",
            public_key="pk-test",
            secret_key="sk-test",
        )


def test_init_langfuse_returns_false_without_keys() -> None:
    """Langfuse installed but no keys -> False."""
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            return MagicMock(Langfuse=MagicMock())
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with patch.object(importlib, "import_module", side_effect=fake_import):
        assert langfuse_mod.init_langfuse() is False


def test_init_langfuse_returns_false_when_host_unreachable() -> None:
    fake_module = MagicMock()
    fake_module.Langfuse = MagicMock()
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            return fake_module
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(langfuse_mod, "_ping", return_value=False),
    ):
        result = langfuse_mod.init_langfuse(
            host="http://localhost:3000",
            public_key="pk-test",
            secret_key="sk-test",
        )
    assert result is False
    fake_module.Langfuse.assert_not_called()


def test_init_langfuse_succeeds_when_host_up() -> None:
    fake_client = MagicMock()
    fake_module = MagicMock()
    fake_module.Langfuse = MagicMock(return_value=fake_client)
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            return fake_module
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(langfuse_mod, "_ping", return_value=True),
    ):
        result = langfuse_mod.init_langfuse(
            host="http://localhost:3000",
            public_key="pk-test",
            secret_key="sk-test",
        )
    assert result is True
    fake_module.Langfuse.assert_called_once_with(
        public_key="pk-test",
        secret_key="sk-test",
        host="http://localhost:3000",
    )


# ---------------------------------------------------------------------------
# log_trace
# ---------------------------------------------------------------------------


def test_log_trace_returns_none_when_client_unconfigured() -> None:
    """No client + no env keys -> lazy init fails, returns None, never raises."""
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            return MagicMock(Langfuse=MagicMock())
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with patch.object(importlib, "import_module", side_effect=fake_import):
        assert langfuse_mod.log_trace(name="t", input={"q": "x"}, output={"a": "y"}) is None


def test_log_trace_returns_id_on_success() -> None:
    """When the client is configured, log_trace returns a non-empty trace id."""
    fake_client = MagicMock()
    fake_client.trace = MagicMock()
    fake_module = MagicMock()
    fake_module.Langfuse = MagicMock(return_value=fake_client)
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            return fake_module
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(langfuse_mod, "_ping", return_value=True),
    ):
        langfuse_mod.init_langfuse(
            host="http://localhost:3000",
            public_key="pk-test",
            secret_key="sk-test",
        )
        trace_id = langfuse_mod.log_trace(
            name="agent_turn",
            input={"prompt": "hi"},
            output={"reply": "yo"},
            metadata={"run_id": "r-1"},
        )
    assert isinstance(trace_id, str)
    assert len(trace_id) > 0
    fake_client.trace.assert_called_once()
    call_kwargs = fake_client.trace.call_args.kwargs
    assert call_kwargs["name"] == "agent_turn"
    assert call_kwargs["input"] == {"prompt": "hi"}
    assert call_kwargs["output"] == {"reply": "yo"}
    assert call_kwargs["metadata"] == {"run_id": "r-1"}


def test_log_trace_returns_none_when_client_raises() -> None:
    """Client errors are swallowed."""
    fake_client = MagicMock()
    fake_client.trace = MagicMock(side_effect=RuntimeError("server down"))
    fake_module = MagicMock()
    fake_module.Langfuse = MagicMock(return_value=fake_client)
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "langfuse":
            return fake_module
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(langfuse_mod, "_ping", return_value=True),
    ):
        langfuse_mod.init_langfuse(
            host="http://localhost:3000",
            public_key="pk-test",
            secret_key="sk-test",
        )
        assert langfuse_mod.log_trace(name="t", input={}, output={}) is None
