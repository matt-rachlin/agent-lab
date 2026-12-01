"""Unit tests for lab-valkey password injection (SECURITY #3; ADR-077 rev).

The transport URL resolver must:

  * splice ``LAB_VALKEY_PASSWORD`` into any URL that carries no credentials —
    INCLUDING local hosts: the host :6379 valkey requires AUTH since the
    2026-07-11 lockdown, and the old localhost exemption silently produced a
    dead client for ``.env``-only environments (labjobsd, dispatch children —
    2026-07-15 verifier Finding A);
  * stay a no-op when no password is configured (backward compatible);
  * respect a password already present in the URL;
  * read the secret from a file via ``LAB_VALKEY_PASSWORD_FILE``.
"""

from __future__ import annotations

import pytest

from lab.platform.labjobs import _protocol as P

_ENV_KEYS = ("LAB_VALKEY_PASSWORD", "LAB_VALKEY_PASSWORD_FILE", "LABJOBS_REDIS_URL")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in _ENV_KEYS:
        monkeypatch.delenv(k, raising=False)


def test_no_password_leaves_url_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://lab-valkey:6379/0")
    assert P.redis_url() == "redis://lab-valkey:6379/0"


def test_password_injected_for_lab_valkey(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_VALKEY_PASSWORD", "s3cret")
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://lab-valkey:6379/0")
    assert P.redis_url() == "redis://:s3cret@lab-valkey:6379/0"


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_host_valkey_gets_password_too(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    monkeypatch.setenv("LAB_VALKEY_PASSWORD", "s3cret")
    monkeypatch.setenv("LABJOBS_REDIS_URL", f"redis://{host}:6379/0")
    assert P.redis_url() == f"redis://:s3cret@{host}:6379/0"


def test_default_host_valkey_gets_password(monkeypatch: pytest.MonkeyPatch) -> None:
    # No LABJOBS_REDIS_URL set → the 127.0.0.1 default is spliced (authed host valkey).
    monkeypatch.setenv("LAB_VALKEY_PASSWORD", "s3cret")
    assert P.redis_url() == "redis://:s3cret@127.0.0.1:6379/0"


def test_existing_credentials_are_respected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_VALKEY_PASSWORD", "s3cret")
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://:already@lab-valkey:6379/0")
    assert P.redis_url() == "redis://:already@lab-valkey:6379/0"


def test_special_chars_in_password_are_urlencoded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_VALKEY_PASSWORD", "p@ss:w/rd")
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://lab-valkey:6379/0")
    assert P.redis_url() == "redis://:p%40ss%3Aw%2Frd@lab-valkey:6379/0"


def test_password_from_file(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    secret = tmp_path / "valkey-password"
    secret.write_text("filepw\n")  # trailing newline must be stripped
    monkeypatch.setenv("LAB_VALKEY_PASSWORD_FILE", str(secret))
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://lab-valkey:6379/0")
    assert P.redis_url() == "redis://:filepw@lab-valkey:6379/0"


def test_env_password_takes_precedence_over_file(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    secret = tmp_path / "valkey-password"
    secret.write_text("filepw")
    monkeypatch.setenv("LAB_VALKEY_PASSWORD", "envpw")
    monkeypatch.setenv("LAB_VALKEY_PASSWORD_FILE", str(secret))
    monkeypatch.setenv("LABJOBS_REDIS_URL", "redis://lab-valkey:6379/0")
    assert P.redis_url() == "redis://:envpw@lab-valkey:6379/0"
