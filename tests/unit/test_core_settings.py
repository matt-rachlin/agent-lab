"""Unit tests for ``lab.core.settings`` beyond the path-indirection contract.

``test_settings_path_indirection.py`` already pins the re-rootable *path*
fields. This file covers the parts nothing else exercises:

* ``get_settings()`` — the module-level singleton (cache + reuse), which most
  of the lab imports and would break subtly if it rebuilt per call.
* The ``LAB_`` env prefix reaching *non-path* fields (DSN, URLs, pool sizes).
* Programmatic construction overriding env (``Settings(...)``).
* ``extra="ignore"`` — unknown inputs are dropped, not fatal.
* Pinned defaults that other modules assume (pool sizing, s3, litellm URL).
"""

from __future__ import annotations

from typing import Any

import pytest

import lab.core.settings as settings_mod
from lab.core.settings import Settings, get_settings

# Non-path env vars that could bleed in from the ambient shell / .env and skew
# the default-value assertions below.
_NONPATH_VARS = (
    "LAB_PG_DSN",
    "LAB_REDIS_URL",
    "LAB_PG_POOL_MAX_SIZE",
    "LAB_PG_POOL_TIMEOUT_SEC",
    "LAB_S3_ENDPOINT",
    "LAB_S3_BUCKET",
    "LAB_LITELLM_URL",
    "LAB_LITELLM_KEY",
)


@pytest.fixture
def _reset_singleton() -> object:
    settings_mod._settings = None
    yield
    settings_mod._settings = None


# ---- get_settings singleton ---------------------------------------------


@pytest.mark.usefixtures("_reset_singleton")
def test_get_settings_caches_singleton() -> None:
    first = get_settings()
    second = get_settings()
    assert first is second  # same object, not merely equal


@pytest.mark.usefixtures("_reset_singleton")
def test_get_settings_rebuilds_after_reset() -> None:
    first = get_settings()
    settings_mod._settings = None
    second = get_settings()
    assert first is not second


@pytest.mark.usefixtures("_reset_singleton")
def test_get_settings_reflects_env_only_on_first_build(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cache is sticky: an env change after first build is NOT picked up."""
    monkeypatch.setenv("LAB_S3_BUCKET", "first")
    s1 = get_settings()
    assert s1.s3_bucket == "first"
    monkeypatch.setenv("LAB_S3_BUCKET", "second")
    assert get_settings().s3_bucket == "first"  # still cached


# ---- LAB_ env prefix on non-path fields ---------------------------------


@pytest.mark.parametrize(
    ("env_var", "field", "value", "expected"),
    [
        ("LAB_PG_DSN", "pg_dsn", "postgresql://x@/other", "postgresql://x@/other"),
        ("LAB_REDIS_URL", "redis_url", "redis://h:6380/1", "redis://h:6380/1"),
        ("LAB_S3_BUCKET", "s3_bucket", "mybucket", "mybucket"),
        ("LAB_LITELLM_URL", "litellm_url", "http://p:14000", "http://p:14000"),
        ("LAB_PG_POOL_MAX_SIZE", "pg_pool_max_size", "16", 16),
        ("LAB_PG_POOL_TIMEOUT_SEC", "pg_pool_timeout_sec", "2.5", 2.5),
    ],
)
def test_env_prefix_overrides_nonpath_field(
    monkeypatch: pytest.MonkeyPatch,
    env_var: str,
    field: str,
    value: str,
    expected: object,
) -> None:
    monkeypatch.setenv(env_var, value)
    assert getattr(Settings(), field) == expected


def test_programmatic_override_beats_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_S3_BUCKET", "fromenv")
    assert Settings(s3_bucket="explicit").s3_bucket == "explicit"


def test_extra_inputs_ignored_not_fatal() -> None:
    """extra="ignore" — an unknown field must be dropped, not raise."""
    unknown: dict[str, Any] = {"this_field_does_not_exist": "whatever"}
    s = Settings(**unknown)
    assert not hasattr(s, "this_field_does_not_exist")


# ---- pinned defaults other modules rely on ------------------------------


def test_pool_defaults_are_lazy_and_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    for v in _NONPATH_VARS:
        monkeypatch.delenv(v, raising=False)
    s = Settings()
    assert s.pg_pool_max_size == 8
    assert s.pg_pool_timeout_sec == 10.0


def test_s3_and_litellm_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for v in _NONPATH_VARS:
        monkeypatch.delenv(v, raising=False)
    s = Settings()
    assert s.s3_endpoint == "http://localhost:9000"
    assert s.s3_bucket == "lab"
    assert s.s3_access_key == "labadmin"
    # litellm defaults to the socat hostfwd port, not the container's :4000.
    assert s.litellm_url == "http://127.0.0.1:14000"
