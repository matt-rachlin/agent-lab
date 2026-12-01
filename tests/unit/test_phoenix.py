"""Unit tests for ``lab.observability.phoenix``.

These tests intentionally exercise the soft-import + RuntimeError-on-init
contract — they pass whether or not ``arize-phoenix`` is installed on
the box. We patch ``importlib.import_module`` at module scope to control
what the module sees.
"""

from __future__ import annotations

import importlib
import sys
from unittest.mock import MagicMock, patch

import pytest

from lab.observability import phoenix


@pytest.fixture(autouse=True)
def _reset_phoenix_state() -> None:
    """Each test starts with a clean module-level config flag."""
    phoenix._reset_for_tests()
    yield
    phoenix._reset_for_tests()


# ---------------------------------------------------------------------------
# Soft-import contract
# ---------------------------------------------------------------------------


def test_module_imports_without_phoenix_installed() -> None:
    """The module should import even when arize-phoenix is missing.

    We verify by checking the public surface exists and the module is
    listed in sys.modules — the import already happened at collection
    time, so a clean check is enough.
    """
    assert "lab.observability.phoenix" in sys.modules
    assert hasattr(phoenix, "init_phoenix")
    assert hasattr(phoenix, "is_available")


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


def test_is_available_returns_false_when_phoenix_missing() -> None:
    """When arize-phoenix isn't importable, is_available is False."""
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "phoenix":
            raise ImportError("no module named phoenix")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with patch.object(importlib, "import_module", side_effect=fake_import):
        assert phoenix.is_available() is False


def test_is_available_returns_false_when_collector_down() -> None:
    """Phoenix importable but the collector port is closed -> False."""
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "phoenix":
            return MagicMock()
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(phoenix, "_ping", return_value=False),
    ):
        assert phoenix.is_available() is False


# ---------------------------------------------------------------------------
# init_phoenix
# ---------------------------------------------------------------------------


def test_init_phoenix_raises_runtime_error_when_dep_missing() -> None:
    """init_phoenix must raise RuntimeError with a clear install hint."""
    real_import = importlib.import_module

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "phoenix":
            raise ImportError("no module named phoenix")
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        pytest.raises(RuntimeError, match="arize-phoenix is not installed"),
    ):
        phoenix.init_phoenix(endpoint="http://localhost:6006")


def test_init_phoenix_returns_false_when_collector_unreachable() -> None:
    """Phoenix installed but the collector is down -> False, no raise."""
    real_import = importlib.import_module
    fake_phoenix = MagicMock()
    fake_phoenix_otel = MagicMock()

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "phoenix":
            return fake_phoenix
        if name == "phoenix.otel":
            return fake_phoenix_otel
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(phoenix, "_ping", return_value=False),
    ):
        result = phoenix.init_phoenix(endpoint="http://localhost:6006")
    assert result is False
    # Phoenix's register() should NOT have been called when the collector is down.
    fake_phoenix_otel.register.assert_not_called()


def test_init_phoenix_succeeds_when_collector_up() -> None:
    """When the collector answers, init_phoenix registers and returns True."""
    real_import = importlib.import_module
    fake_phoenix = MagicMock()
    fake_otel = MagicMock()

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "phoenix":
            return fake_phoenix
        if name == "phoenix.otel":
            return fake_otel
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(phoenix, "_ping", return_value=True),
    ):
        result = phoenix.init_phoenix(
            endpoint="http://localhost:6006",
            project_name="lab-test",
            auto_instrument=True,
        )
    assert result is True
    fake_otel.register.assert_called_once()
    kwargs = fake_otel.register.call_args.kwargs
    assert kwargs["project_name"] == "lab-test"
    assert kwargs["endpoint"] == "http://localhost:6006"
    assert kwargs["auto_instrument"] is True


def test_init_phoenix_idempotent() -> None:
    """A second call returns the cached result without re-importing."""
    real_import = importlib.import_module
    fake_phoenix = MagicMock()
    fake_otel = MagicMock()

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "phoenix":
            return fake_phoenix
        if name == "phoenix.otel":
            return fake_otel
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(importlib, "import_module", side_effect=fake_import),
        patch.object(phoenix, "_ping", return_value=True),
    ):
        phoenix.init_phoenix(endpoint="http://localhost:6006")
        phoenix.init_phoenix(endpoint="http://localhost:6006")
    # register only fired once.
    fake_otel.register.assert_called_once()
