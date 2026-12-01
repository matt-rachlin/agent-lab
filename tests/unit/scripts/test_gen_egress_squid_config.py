"""CLI tests for scripts/gen_egress_squid_config.py.

Prove the two wiring additions that make the DECLARED per-agent allowlist reach
the squid boundary:

* ``--allowlist AGENT=FILE`` folds a legacy ``authorized_domains.txt`` in as an
  agent-scoped, deny-by-default ACL (permit declared host, deny everything else);
* ``--verify FILE`` fails closed on the inert legacy global-allowlist config and
  passes on a generated per-agent config.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _REPO_ROOT / "scripts" / "gen_egress_squid_config.py"

_LEGACY_GLOBAL_CONFIG = """
http_port 3128
acl authorized_domains dstdomain "/etc/squid/authorized_domains.txt"
acl authed proxy_auth REQUIRED
http_access allow authed authorized_domains
http_access deny all
"""


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("_gen_egress", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_allowlist_flag_renders_per_agent_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mod = _load()
    allow = tmp_path / "authorized_domains.txt"
    allow.write_text("# gate\nhostA.example.com\n", encoding="utf-8")
    out = tmp_path / "squid.conf"
    rc = mod.main(["--allowlist", f"web-operator={allow}", "-o", str(out)])
    assert rc == 0
    cfg = out.read_text(encoding="utf-8")
    assert "acl dom_web-operator dstdomain hostA.example.com" in cfg
    assert "http_access allow user_web-operator dom_web-operator" in cfg
    assert "hostB.example.com" not in cfg
    assert cfg.rstrip().count("http_access deny all") == 1
    # And the rendered config self-verifies as enforcing.
    assert mod.main(["--verify", str(out)]) == 0


def test_verify_flags_inert_legacy_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mod = _load()
    cfg = tmp_path / "squid.conf"
    cfg.write_text(_LEGACY_GLOBAL_CONFIG, encoding="utf-8")
    rc = mod.main(["--verify", str(cfg)])
    assert rc == 3
    err = capsys.readouterr().err.lower()
    assert "inert" in err
    assert "not per-agent" in err


def test_no_policies_returns_nonzero(tmp_path: Path) -> None:
    mod = _load()
    allow = tmp_path / "authorized_domains.txt"
    # Only on-bridge / loopback names -> no off-box hosts -> nothing to render.
    allow.write_text("localhost\n127.0.0.1\nlab-litellm\n", encoding="utf-8")
    assert mod.main(["--allowlist", f"web-operator={allow}"]) == 1
