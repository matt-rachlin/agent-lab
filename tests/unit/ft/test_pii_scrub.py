"""Pins PII scrub behavior per 2026-06-15 audit P4.7."""

import importlib.util
import sys
from pathlib import Path

_PII_PATH = Path("/data/lab/ft/pii_scrub.py")


def _load():
    spec = importlib.util.spec_from_file_location("_pii_scrub", _PII_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_pii_scrub"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_email_redacted():
    if not _PII_PATH.exists():
        import pytest

        pytest.skip("/data/lab/ft/pii_scrub.py not present")
    mod = _load()
    c = mod.ScrubCounters()
    out = mod.scrub_text("contact ayumihamasaki@gmail.com about that", c)
    assert "<EMAIL>" in out
    assert "ayumihamasaki" not in out
    assert c.emails == 1


def test_example_domain_allowlisted():
    if not _PII_PATH.exists():
        import pytest

        pytest.skip("/data/lab/ft/pii_scrub.py not present")
    mod = _load()
    c = mod.ScrubCounters()
    out = mod.scrub_text("see jane.doe@example.com", c)
    assert "jane.doe@example.com" in out
    assert c.emails == 0


def test_aws_example_key_preserved():
    if not _PII_PATH.exists():
        import pytest

        pytest.skip("/data/lab/ft/pii_scrub.py not present")
    mod = _load()
    c = mod.ScrubCounters()
    out = mod.scrub_text("AKIAIOSFODNN7EXAMPLE", c)
    assert "AKIAIOSFODNN7EXAMPLE" in out


def test_aws_real_looking_key_redacted():
    if not _PII_PATH.exists():
        import pytest

        pytest.skip("/data/lab/ft/pii_scrub.py not present")
    mod = _load()
    c = mod.ScrubCounters()
    out = mod.scrub_text("AKIA1234567890ABCDEF", c)
    assert "<AWS_KEY>" in out
    assert c.aws_keys == 1


def test_recipient_email_in_tool_call_redacted():
    # Tool calls with a `recipient` parameter that happens to be a real-looking email.
    if not _PII_PATH.exists():
        import pytest

        pytest.skip("/data/lab/ft/pii_scrub.py not present")
    mod = _load()
    c = mod.ScrubCounters()
    record = {
        "function": "send_email",
        "args": {"recipient": "deminian@pjstar.com", "body": "hi"},
    }
    out = mod.scrub_record(record, c)
    assert out["args"]["recipient"] == "<EMAIL>"
